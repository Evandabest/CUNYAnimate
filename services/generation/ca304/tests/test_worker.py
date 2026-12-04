import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread
from time import monotonic, sleep

import pytest

from services.generation.ca204.fixtures import FixtureStoryboardPlanner, evidence_fixture
from services.generation.ca204.storyboard import OutputBudget, validate_and_freeze
from services.generation.ca304.audio import AzureVoice, SAMPLE_RATE, WordBoundary, write_pcm
from services.generation.ca304.limits import WorkerLimits
from services.generation.runtime import ProviderFailure, run_provider
from services.generation.ca304.toolkit import supervise
from services.generation.ca304.worker import RenderCancelled, render_storyboard


@pytest.fixture
def storyboard():
    evidence = evidence_fixture()
    return FixtureStoryboardPlanner().plan(evidence, evidence["question"], OutputBudget()).to_dict()


class FakeVoice:
    name = "synthetic test voice"

    def __init__(self, clips):
        self.clips = iter(clips)
        self.calls = []

    def synthesize(self, text, path, checkpoint):
        self.calls.append(text)
        count, words = next(self.clips)
        write_pcm(path, b"\0\0" * count)
        return words


class InspectRenderer:
    def __init__(self):
        self.calls = 0

    def render(self, workspace, checkpoint):
        self.calls += 1
        assert (workspace / "lesson.vtt").is_file()
        assert not (workspace / "source-manifest.json").exists()
        make_mp4(workspace)


def make_mp4(workspace, *, audio=True, video_short=False):
    timeline = json.loads((workspace / "timeline.json").read_text())
    duration = timeline["totalFrames"] / timeline["fps"]
    command = [
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
        f"color=s=32x32:r=30:d={duration - 1 if video_short else duration}",
    ]
    if audio:
        command += ["-i", str(workspace / "narration.wav"), "-c:a", "aac"]
    subprocess.run([*command, "-c:v", "mpeg4", str(workspace / "lesson.mp4")], check=True, timeout=10)


def read_output(manifest):
    return tuple(
        json.loads((manifest.parent / name).read_text())
        for name in (manifest.name, "lecture.json", "timeline.json")
    )


def test_azure_permission_and_narration_payload(storyboard, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv("AZURE_SPEECH_KEY", "synthetic-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "syntheticregion")
    monkeypatch.setenv("AZURE_SPEECH_VOICE", "synthetic-prebuilt-voice")

    def synthesize(request, args, timeout, checkpoint):
        checkpoint()
        key, region, voice, text, destination = args
        assert (key, region, voice) == ("synthetic-key", "syntheticregion", "synthetic-prebuilt-voice")
        calls.append(text)
        write_pcm(destination, b"\x01\x00" * SAMPLE_RATE)
        return []

    monkeypatch.setattr("services.generation.ca304.audio.run_provider", synthesize)
    with pytest.raises(ValueError, match="requires permission"):
        AzureVoice()
    with pytest.raises(ValueError, match="requires permission"):
        AzureVoice(processing_permitted=False)
    assert calls == []

    class LocalRenderer:
        def render(self, workspace, checkpoint):
            checkpoint()
            lecture = json.loads((workspace / "lecture.json").read_text())
            for segment in lecture["segments"]:
                audio = workspace / segment["audio"]
                assert audio.is_file() and audio.read_bytes().startswith(b"RIFF")
            assert (workspace / "narration.wav").is_file()

    # This boundary rehearsal observes the inputs passed to the local renderer.
    monkeypatch.setattr("services.generation.ca304.worker.validate_staged", lambda *args: None)
    render_storyboard(storyboard, tmp_path, AzureVoice(processing_permitted=True), LocalRenderer())
    assert calls == ["\n".join(cue["text"] for cue in scene["narration"]) for scene in storyboard["scenes"]]


@pytest.mark.parametrize(("first_count", "second_frame", "total_frames", "second_time"), [
    (48_000, 60, 165, "00:00:02.000"),
    (54_000, 68, 173, "00:00:02.250"),
])
def test_scene_mapping_and_cumulative_samples(storyboard, tmp_path, first_count, second_frame, total_frames, second_time):
    voice = FakeVoice([(first_count, []), (84_000, [])])
    path = render_storyboard(storyboard, tmp_path, voice, InspectRenderer())
    manifest, lecture, timeline = read_output(path)
    assert timeline["totalFrames"] == total_frames
    assert timeline["segments"][1]["startFrame"] == second_frame
    assert timeline["segments"][0]["frames"] == second_frame
    assert sum(scene["frames"] for scene in timeline["segments"]) == total_frames
    assert second_time in (path.parent / "lesson.vtt").read_text()
    assert manifest["script_revision"] == timeline["script_revision"] == storyboard["script_revision"]
    assert manifest["sources"] == storyboard["sources"]
    assert [scene["id"] for scene in lecture["segments"]] == ["push", "pop"]
    assert [scene["audio"] for scene in lecture["segments"]] == ["audio/push.wav", "audio/pop.wav"]
    assert [scene["citation_ids"] for scene in lecture["segments"]] == [
        scene["citation_ids"] for scene in storyboard["scenes"]
    ]
    assert {"Stack", "Top", "Push A", "Empty", "A"} <= {
        item.get("chalk") for item in lecture["segments"][0]["board"]
    }
    assert "[A] → []" in [item.get("chalk") for item in lecture["segments"][1]["board"]]


def revise(storyboard):
    payload = {key: value for key, value in storyboard.items() if key not in ("script_revision", "sources")}
    for scene in payload["scenes"]:
        scene.pop("timing")
    scene = payload["scenes"][0]
    scene["narration"] = [{"id": "start", "text": "Start"}, {"id": "push", "text": "Push A"}]
    scene["visuals"][0]["narration_cue_id"] = "start"
    for visual in scene["visuals"][1:]:
        visual["narration_cue_id"] = "push"
    result = validate_and_freeze({"result": {"status": "ok", "storyboard": payload}}, storyboard["sources"], OutputBudget())
    return result.to_dict()


@pytest.mark.parametrize("word_events", [True, False])
def test_cue_timing_and_fresh_audio(storyboard, tmp_path, word_events):
    original_revision = storyboard["script_revision"]
    revised = revise(storyboard)
    words = [
        WordBoundary("Start", 0, 1_000_000, 4_000_000),
        WordBoundary("Push", 6, 10_000_000, 13_000_000),
        WordBoundary("A", 11, 14_000_000, 17_000_000),
    ]
    clips = [(48_000, words)] if word_events else [(48_000, []), (24_000, []), (36_000, [])]
    voice = FakeVoice([*clips, (84_000, [])])
    path = render_storyboard(revised, tmp_path, voice, InspectRenderer())
    manifest, lecture, timeline = read_output(path)
    first, second = timeline["segments"]
    assert timeline["script_revision"] != original_revision
    assert manifest["script_revision"] == revised["script_revision"]
    assert first["cues"][1] == {
        "id": "push", "start_sample": SAMPLE_RATE,
        "end_sample": 40_800 if word_events else 60_000, "start_frame": 30,
    }
    assert second["startFrame"] == (60 if word_events else 75)
    assert first["timing_method"] == ("word_boundary" if word_events else "cue_clip")
    assert bool(first["word_boundaries"]) == word_events
    assert next(item["at"] for item in lecture["segments"][0]["board"] if item.get("chalk") == "Push A") == 30
    assert "push\n00:00:01.000 -->" in (path.parent / "lesson.vtt").read_text()
    expected_calls = ["Start\nPush A"] if word_events else ["Start\nPush A", "Start", "Push A"]
    assert voice.calls[:-1] == expected_calls


@pytest.mark.parametrize("change", ["expression", "narration", "scene_type", "scene_path"])
def test_invalid_frozen_input_fails_before_synthesis(storyboard, tmp_path, change):
    if change == "expression":
        storyboard["scenes"][1]["visuals"][1]["step_number"] = 0
    elif change == "narration":
        storyboard["scenes"][0]["narration"][0]["text"] = "Modified after freezing."
    elif change == "scene_type":
        storyboard["scenes"][0]["type"] = "custom_code"
    else:
        storyboard["scenes"][0]["id"] = "../other-attempt"
    voice, renderer = FakeVoice([]), InspectRenderer()
    with pytest.raises(ValueError, match="valid frozen"):
        render_storyboard(storyboard, tmp_path, voice, renderer)
    assert voice.calls == []
    assert renderer.calls == 0
    assert list(tmp_path.iterdir()) == []


def test_render_waits_for_every_scene_clip(storyboard, tmp_path):
    entered, release = Event(), Event()
    renderer = InspectRenderer()
    failures = []

    class BlockingVoice(FakeVoice):
        def synthesize(self, text, path, checkpoint):
            if self.calls:
                entered.set()
                assert release.wait(5)
                raise RuntimeError("Second synthesis failed.")
            return super().synthesize(text, path, checkpoint)

    def run():
        try:
            render_storyboard(storyboard, tmp_path, BlockingVoice([(48_000, [])]), renderer)
        except RuntimeError as error:
            failures.append(str(error))

    thread = Thread(target=run)
    thread.start()
    try:
        assert entered.wait(5)
        assert renderer.calls == 0
        assert not list(tmp_path.rglob("timeline.json"))
    finally:
        release.set()
        thread.join(5)
    assert renderer.calls == 0
    assert failures == ["Second synthesis failed."]
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("interrupt", [True, False])
def test_render_process_cancel_and_failure_cleanup(storyboard, tmp_path, interrupt):
    work = tmp_path / "work"
    work.mkdir()
    pid_file = tmp_path / "render.pid"
    child = r"""
from pathlib import Path
import os
import sys
import time
Path('lesson.mp4').write_bytes(b'partial')
Path(sys.argv[1]).write_text(str(os.getpid()))
if sys.argv[2] == 'True':
    time.sleep(30)
raise SystemExit(7)
"""

    class ProcessRenderer:
        def render(self, workspace, checkpoint):
            supervise(
                [sys.executable, "-c", child, str(pid_file), str(interrupt)],
                workspace, workspace / "render.log", checkpoint, 10, "Test renderer",
            )

    failure = RenderCancelled if interrupt else RuntimeError
    message = "cancelled" if interrupt else "exited with status 7"
    with pytest.raises(failure, match=message):
        render_storyboard(
            storyboard, work, FakeVoice([(48_000, []), (84_000, [])]), ProcessRenderer(),
            cancelled=lambda: interrupt and pid_file.exists(),
        )
    assert list(work.iterdir()) == []
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


@pytest.mark.parametrize(("fault", "message"), [
    ("corrupt", "MP4 probe exited"),
    ("no_audio", "requires one readable audio track"),
    ("short_video", "track duration"),
    ("captions", "WebVTT timing"),
    ("stale_timeline", "mismatched timeline"),
    ("missing_source", "mismatched source manifest"),
    ("outside", "unsafe link"),
])
def test_invalid_staged_media_is_removed(storyboard, tmp_path, monkeypatch, fault, message):
    work = tmp_path / "work"
    work.mkdir()
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"outside")

    class BadRenderer:
        def render(self, workspace, checkpoint):
            if fault == "corrupt":
                (workspace / "lesson.mp4").write_bytes(b"broken")
            elif fault == "outside":
                (workspace / "lesson.mp4").symlink_to(outside)
            else:
                make_mp4(workspace, audio=fault != "no_audio", video_short=fault == "short_video")
            if fault == "captions":
                path = workspace / "lesson.vtt"
                path.write_text(path.read_text().replace("00:00:02.000", "00:05:02.000", 1))
            if fault == "stale_timeline":
                path = workspace / "timeline.json"
                timeline = json.loads(path.read_text())
                timeline["script_revision"] = "stale"
                path.write_text(json.dumps(timeline))

    if fault == "missing_source":
        from services.generation.ca304 import worker
        original = worker.write_json

        def write_json(path, value):
            if path.name == "source-manifest.json":
                value = {**value, "sources": {}}
            original(path, value)

        monkeypatch.setattr(worker, "write_json", write_json)

    with pytest.raises(RuntimeError, match=message):
        render_storyboard(storyboard, work, FakeVoice([(48_000, []), (84_000, [])]), BadRenderer())
    assert list(work.iterdir()) == []
    assert outside.read_bytes() == b"outside"


@pytest.mark.parametrize("fault", ["timeout", "storage"])
def test_running_render_is_terminated_by_worker_limits(storyboard, tmp_path, fault):
    work = tmp_path / "work"
    work.mkdir()
    pid_file = tmp_path / "pids"
    child = """
import os
from pathlib import Path
import subprocess
import sys
import time
descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
Path(sys.argv[1]).write_text(f"{os.getpid()} {descendant.pid}")
if sys.argv[2] == "storage":
    with Path("oversized").open("wb") as output:
        output.truncate(4 * 1024 * 1024)
time.sleep(60)
"""

    class StalledRenderer:
        def render(self, workspace, checkpoint):
            supervise(
                [sys.executable, "-c", child, str(pid_file), fault],
                workspace, workspace / "render.log", checkpoint, 10, "Test renderer",
            )

    started = monotonic()
    with pytest.raises(RuntimeError, match="timed out" if fault == "timeout" else "storage limit"):
        render_storyboard(
            storyboard, work, FakeVoice([(48_000, []), (84_000, [])]), StalledRenderer(),
            limits=WorkerLimits(workspace_bytes=2 * 1024 * 1024, render_seconds=1),
        )
    assert monotonic() - started < 5
    assert list(work.iterdir()) == []
    for pid in map(int, pid_file.read_text().split()):
        deadline = monotonic() + 2
        while True:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            assert monotonic() < deadline, f"Render process {pid} survived cleanup"
            sleep(0.05)


def _stalled_provider(pid_path):
    Path(pid_path).write_text(str(os.getpid()))
    sleep(60)


@pytest.mark.parametrize("cancel", [False, True])
def test_provider_supervisor_stops_blocked_io(tmp_path, cancel):
    pid_path = tmp_path / "provider.pid"

    def checkpoint():
        if cancel and pid_path.exists():
            raise RenderCancelled("cancelled")

    with pytest.raises(RenderCancelled if cancel else ProviderFailure, match="cancelled" if cancel else "timeout"):
        run_provider(_stalled_provider, (pid_path,), 3, checkpoint)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_path.read_text()), 0)


@pytest.mark.parametrize(("code", "message"), [
    ("credentials", "rejected the credentials"),
    ("throttled", "rate-limited"),
    ("timeout", "timed out"),
    ("private provider details", "did not complete narration"),
])
def test_azure_failure_cleans_workspace_and_skips_render(storyboard, tmp_path, monkeypatch, code, message):
    monkeypatch.setenv("AZURE_SPEECH_KEY", "private-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "eastus")

    def fail(*args):
        raise ProviderFailure(code)

    monkeypatch.setattr("services.generation.ca304.audio.run_provider", fail)
    renderer = InspectRenderer()
    with pytest.raises(RuntimeError, match=message) as failure:
        render_storyboard(storyboard, tmp_path, AzureVoice(processing_permitted=True), renderer)
    assert "private" not in str(failure.value)
    assert renderer.calls == 0
    assert list(tmp_path.iterdir()) == []
