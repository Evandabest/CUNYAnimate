import json
import os
import sys
from threading import Event, Thread

import pytest

from services.generation.ca204.fixtures import FixtureStoryboardPlanner, evidence_fixture
from services.generation.ca204.storyboard import OutputBudget, validate_and_freeze
from services.generation.ca304.audio import SAMPLE_RATE, WordBoundary, write_pcm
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
        (workspace / "lesson.mp4").write_bytes(b"fixture output")


def read_output(manifest):
    return tuple(
        json.loads((manifest.parent / name).read_text())
        for name in (manifest.name, "lecture.json", "timeline.json")
    )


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
    scene["visuals"][1]["narration_cue_id"] = "push"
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


@pytest.mark.parametrize("change", ["expression", "narration"])
def test_invalid_frozen_input_fails_before_synthesis(storyboard, tmp_path, change):
    if change == "expression":
        storyboard["scenes"][1]["visuals"][1]["step_number"] = 0
    else:
        storyboard["scenes"][0]["narration"][0]["text"] = "Modified after freezing."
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
