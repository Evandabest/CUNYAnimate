"""Validate the staged v1 worker handoff against the frozen render inputs."""

import json
import math
from pathlib import Path
import re
import shutil

from ..ca204.storyboard import canonical_json
from .toolkit import supervise

ARTIFACTS = {
    "video": "lesson.mp4", "captions": "lesson.vtt", "storyboard": "storyboard.json",
    "timeline": "timeline.json", "toolkit_input": "lecture.json", "narration": "narration.wav",
}
_TIMESTAMP = r"(\d{2,}):([0-5]\d):([0-5]\d)\.(\d{3})"
_CUE_TIMING = re.compile(f"{_TIMESTAMP} --> {_TIMESTAMP}", re.ASCII)
# This accommodates one frame of rounding and AAC encoder padding in the
# pinned toolkit's MP4 while checking every track independently.
_CONTAINER_TOLERANCE_FRAMES = 2
_LOCAL_MP4 = [
    "-protocol_whitelist", "file", "-f", "mov",
    "-enable_drefs", "0", "-use_absolute_path", "0",
]


def artifact(workspace, relative):
    path = workspace / relative
    if (Path(relative).is_absolute() or not path.resolve().is_relative_to(workspace)
            or path.is_symlink() or not path.is_file() or not path.stat().st_size):
        raise RuntimeError("Validation found a missing or unsafe staged artifact.")
    return path


def _validate_json(path, expected, label):
    try:
        matches = canonical_json(json.loads(path.read_text(encoding="utf-8"))) == canonical_json(expected)
    except (OSError, ValueError, RecursionError):
        matches = False
    if not matches:
        raise RuntimeError(f"Validation found mismatched {label}.")


def _cue_ms(parts):
    hours, minutes, seconds, milliseconds = map(int, parts)
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds


def validate_captions(path, expected, duration):
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise RuntimeError("Validation could not read the WebVTT captions.") from None
    blocks = content.strip("\n").split("\n\n")
    if blocks[0] != "WEBVTT":
        raise RuntimeError("Validation found an invalid WebVTT header.")
    last_end = 0
    for block in blocks[1:]:
        lines = block.splitlines()
        timing = _CUE_TIMING.fullmatch(lines[1]) if len(lines) == 3 else None
        if not timing or not lines[2].strip():
            raise RuntimeError("Validation found an invalid WebVTT cue.")
        start, end = _cue_ms(timing.groups()[:4]), _cue_ms(timing.groups()[4:])
        if not last_end <= start < end <= round(1000 * duration):
            raise RuntimeError("Validation found WebVTT timing outside the video or overlapping cues.")
        last_end = end
    if content != expected:
        raise RuntimeError("Validation found WebVTT cues that differ from the audio timeline.")


def _probe_mp4(workspace, timeline, checkpoint):
    ffprobe, ffmpeg = shutil.which("ffprobe"), shutil.which("ffmpeg")
    if not ffprobe or not ffmpeg:
        raise RuntimeError("Install ffprobe and ffmpeg for MP4 validation.")
    probe_path = workspace / ".probe.json"
    log = workspace / ".probe.log"
    with probe_path.open("xb") as output:
        supervise(
            [ffprobe, "-v", "error", *_LOCAL_MP4,
             "-show_entries", "format=duration:stream=codec_type,start_time,duration",
             "-of", "json", "lesson.mp4"],
            workspace, log, checkpoint, 15, "MP4 probe", stdout=output,
        )

    expected_audio = timeline["total_samples"] / timeline["sample_rate"]
    expected_video = timeline["totalFrames"] / timeline["fps"]
    tolerance = _CONTAINER_TOLERANCE_FRAMES / timeline["fps"]
    try:
        probe = json.loads(probe_path.read_text(encoding="utf-8"))
        audio, video = (
            [stream for stream in probe["streams"] if stream["codec_type"] == kind]
            for kind in ("audio", "video")
        )
        if len(audio) != 1 or len(video) != 1:
            raise RuntimeError("MP4 validation requires one readable audio track and one readable video track.")
        duration = float(probe["format"]["duration"])
        track_ends = []
        for stream, expected in ((audio[0], expected_audio), (video[0], expected_video)):
            start = float(stream["start_time"])
            length = float(stream["duration"])
            end = start + length
            if not (math.isfinite(length) and length > 0 and abs(start) <= tolerance
                    and abs(length - expected) <= tolerance and abs(end - expected) <= tolerance):
                raise RuntimeError("MP4 track duration does not match the narration timeline.")
            track_ends.append(end)
        if not abs(duration - max(expected_audio, expected_video)) <= tolerance:
            raise RuntimeError("MP4 container duration does not match the narration timeline.")
    except (OSError, TypeError, KeyError, ValueError):
        raise RuntimeError("MP4 validation could not read the media durations.") from None

    supervise(
        [ffmpeg, "-nostdin", "-v", "error", "-xerror", *_LOCAL_MP4, "-i", "lesson.mp4",
         "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
        workspace, workspace / ".decode.log", checkpoint, 60, "MP4 decode",
    )
    for path in (probe_path, log, workspace / ".decode.log"):
        path.unlink()
    return min(duration, track_ends[1])


def validate_staged(workspace, manifest, storyboard, lecture, timeline, captions, checkpoint):
    manifest_path = artifact(workspace, "source-manifest.json")
    # Compare with the in-memory snapshot, including script, cue, and citation
    # identifiers, physical pages, and source revisions.
    _validate_json(manifest_path, manifest, "source manifest metadata")
    paths = {key: artifact(manifest_path.parent, value) for key, value in manifest["artifacts"].items()}
    for scene in manifest["scenes"]:
        artifact(manifest_path.parent, scene["audio"])
    for label, expected in (("storyboard", storyboard), ("timeline", timeline), ("toolkit_input", lecture)):
        _validate_json(paths[label], expected, label)
    duration = _probe_mp4(workspace, timeline, checkpoint)
    validate_captions(paths["captions"], captions, duration)
