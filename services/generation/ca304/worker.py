"""Stage a rendered lesson from a validated, frozen CA-204 storyboard."""

from pathlib import Path
import tempfile
from time import monotonic

from ..ca104.render import REVISION, write_json
from ..ca204.storyboard import (
    FrozenStoryboard, MAX_NARRATION_CHARS, MAX_SCENES, OutputBudget, validate_and_freeze,
)
from .audio import Voice, synthesize_scene, write_pcm
from .timeline import make_inputs


class RenderCancelled(RuntimeError):
    pass


def validated_storyboard(frozen):
    try:
        storyboard = frozen.to_dict() if isinstance(frozen, FrozenStoryboard) else frozen
        payload = storyboard.copy()
        payload.pop("script_revision")
        sources = payload.pop("sources")
        if not isinstance(sources, dict) or any(
            not isinstance(source, dict) or set(source) != {"document_id", "source_revision", "page"}
            or not all(isinstance(source[key], str) and source[key].strip() for key in ("document_id", "source_revision"))
            or type(source["page"]) is not int or source["page"] < 1
            for source in sources.values()
        ):
            raise ValueError
        payload["scenes"] = [
            {key: value for key, value in scene.items() if key != "timing"} for scene in payload["scenes"]
        ]
        verified = validate_and_freeze(
            {"result": {"status": "ok", "storyboard": payload}},
            sources, OutputBudget(max_scenes=MAX_SCENES, max_narration_chars=MAX_NARRATION_CHARS),
        )
        if isinstance(verified, FrozenStoryboard) and verified.to_dict() == storyboard:
            return storyboard
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    raise ValueError("Expected a valid frozen CA-204 storyboard and matching script revision.")


def render_storyboard(
    frozen: FrozenStoryboard | dict, work_dir: Path, voice: Voice, renderer, *,
    progress=lambda stage: None, cancelled=lambda: False,
) -> Path:
    """Return the final source manifest path in a private, unique attempt directory."""

    def checkpoint():
        if cancelled():
            raise RenderCancelled("Storyboard render cancelled.")

    started = monotonic()
    checkpoint()
    storyboard = validated_storyboard(frozen)
    # A caller-owned root can hold simultaneous attempts. TemporaryDirectory cleans
    # failed attempts, while a successful attempt is moved to a separate directory.
    with tempfile.TemporaryDirectory(prefix=".ca304-", dir=work_dir) as temporary:
        workspace = Path(temporary)
        audio = workspace / "audio"
        audio.mkdir()
        write_json(workspace / "storyboard.json", storyboard)
        progress("synthesizing")
        clips = []
        for scene in storyboard["scenes"]:
            checkpoint()
            clips.append(synthesize_scene(scene, voice, audio / f'{scene["id"]}.wav', checkpoint))

        checkpoint()
        progress("timing")
        lecture, timeline, captions = make_inputs(storyboard, clips)
        write_pcm(workspace / "narration.wav", b"".join(clip[0] for clip in clips))
        write_json(workspace / "lecture.json", lecture)
        write_json(workspace / "timeline.json", timeline)
        (workspace / "lesson.vtt").write_text(captions, encoding="utf-8")

        checkpoint()
        progress("rendering")
        render_started = monotonic()
        renderer.render(workspace, checkpoint)
        render_seconds = monotonic() - render_started
        checkpoint()
        mp4 = workspace / "lesson.mp4"
        if not mp4.is_file() or not mp4.stat().st_size:
            raise RuntimeError("Renderer returned without a staged MP4.")

        write_json(workspace / "source-manifest.json", {
            "schema_version": "1.0.0",
            "script_revision": storyboard["script_revision"],
            "sources": storyboard["sources"],
            "scenes": [
                {"id": scene["id"], "citation_ids": scene["citation_ids"], "audio": timing["audio"],
                 "start_sample": timing["start_sample"], "end_sample": timing["end_sample"], "cues": timing["cues"]}
                for scene, timing in zip(storyboard["scenes"], timeline["segments"], strict=True)
            ],
            "artifacts": {
                "video": "lesson.mp4", "captions": "lesson.vtt", "storyboard": "storyboard.json",
                "timeline": "timeline.json", "toolkit_input": "lecture.json", "narration": "narration.wav",
            },
            "voice": voice.name, "toolkit_revision": REVISION,
            "sample_rate": timeline["sample_rate"], "total_samples": timeline["total_samples"],
            "fps": timeline["fps"], "video_frames": timeline["totalFrames"],
            "render_seconds": render_seconds, "wall_seconds": monotonic() - started,
        })
        checkpoint()
        # The unique temporary basename makes the final directory unique too.
        staged = workspace.with_name(workspace.name.removeprefix("."))
        workspace.rename(staged)
        return staged / "source-manifest.json"
