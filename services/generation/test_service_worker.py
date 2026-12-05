import os
from pathlib import Path
import shutil
import sys
import threading

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from cunyanimate_api.jobs import WorkerCancelled, WorkerContext, WorkerError, _output_validator  # noqa: E402

from services.generation.ca204.fixtures import FixtureStoryboardPlanner, evidence_fixture  # noqa: E402
from services.generation.ca204.storyboard import OutputBudget, PlanningError  # noqa: E402
from services.generation.ca304.tests.test_worker import FakeVoice, InspectRenderer  # noqa: E402
from services.generation.ca304.frames import FrameRenderer, board_states  # noqa: E402
from services.generation.service_worker import LiveWorker, LocalSpeech  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg required")


class Planner:
    def __init__(self, result=None):
        self.result = result
        self.calls = []

    def plan(self, evidence, question, budget, *, processing_permitted=False, checkpoint=lambda: None):
        self.calls.append((question, processing_permitted))
        return self.result or FixtureStoryboardPlanner().plan(evidence, question, budget)


def context(tmp_path, cancel=None):
    stages = []
    workspace = tmp_path / "job"
    workspace.mkdir()
    return WorkerContext(
        job_id="job-1", snapshot=evidence_fixture(), origin_links={}, workspace=workspace,
        cancel=cancel or threading.Event(), progress=stages.append,
    ), stages


@needs_ffmpeg
def test_live_worker_returns_a_publishable_manifest(tmp_path):
    planner = Planner()
    worker = LiveWorker(planner, FakeVoice([(76_000, []), (84_000, [])]), InspectRenderer())
    ctx, stages = context(tmp_path)
    manifest = worker.run(ctx)

    assert not list(_output_validator().iter_errors(manifest))
    assert manifest["job_id"] == "job-1"
    for kind in ("video", "captions", "source_metadata"):
        path = (ctx.workspace / manifest["artifacts"][kind]["path"]).resolve()
        assert path.is_file() and path.is_relative_to(ctx.workspace.resolve())
    assert stages == ["planning", "synthesis", "timing", "rendering", "validation"]
    assert planner.calls == [(evidence_fixture()["question"], True)]


@pytest.mark.parametrize("code, job_code", [
    ("insufficient_evidence", "script_invalid"),
    ("invalid_storyboard", "script_invalid"),
    ("generation_timeout", "worker_failed"),
    ("generation_credentials", "worker_failed"),
])
def test_planning_errors_map_to_fixed_job_codes(tmp_path, code, job_code):
    worker = LiveWorker(Planner(PlanningError(code)), FakeVoice([]), InspectRenderer())
    ctx, stages = context(tmp_path)
    with pytest.raises(WorkerError) as failure:
        worker.run(ctx)
    assert failure.value.code == job_code
    assert stages == ["planning"]


def test_narration_failure_is_reported_as_narration_failed(tmp_path):
    class BrokenVoice:
        name = "broken"

        def synthesize(self, text, path, checkpoint):
            raise RuntimeError("provider said something private")

    worker = LiveWorker(Planner(), BrokenVoice(), InspectRenderer())
    ctx, _ = context(tmp_path)
    with pytest.raises(WorkerError) as failure:
        worker.run(ctx)
    assert failure.value.code == "narration_failed"


def test_cancel_before_planning_finishes_raises_worker_cancelled(tmp_path):
    cancel = threading.Event()
    cancel.set()
    worker = LiveWorker(Planner(), FakeVoice([]), InspectRenderer())
    ctx, _ = context(tmp_path, cancel)
    with pytest.raises(WorkerCancelled):
        worker.run(ctx)


def test_from_env_requires_provider_and_toolkit_settings(tmp_path):
    with pytest.raises(ValueError, match="OPENAI"):
        LiveWorker.from_env({})
    with pytest.raises(ValueError, match="BROWSER"):
        LiveWorker.from_env({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m", "CUNYANIMATE_BROWSER": str(tmp_path / "missing")})
    browser = tmp_path / "chrome"
    browser.write_text("")
    with pytest.raises(ValueError, match="TOOLKIT"):
        LiveWorker.from_env({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m", "CUNYANIMATE_BROWSER": str(browser),
                             "CUNYANIMATE_RENDERER": "toolkit", "CUNYANIMATE_TOOLKIT": str(tmp_path)})
    with pytest.raises(ValueError, match="RENDERER"):
        LiveWorker.from_env({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m", "CUNYANIMATE_BROWSER": str(browser),
                             "CUNYANIMATE_RENDERER": "other"})
    with pytest.raises(ValueError, match="SPEECH"):
        LiveWorker.from_env({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m", "CUNYANIMATE_TOOLKIT": str(tmp_path),
                             "CUNYANIMATE_BROWSER": str(browser), "CUNYANIMATE_SPEECH": "other"})
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        worker = LiveWorker.from_env({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "m", "CUNYANIMATE_TOOLKIT": str(tmp_path),
                                      "CUNYANIMATE_BROWSER": str(browser), "CUNYANIMATE_SPEECH": "local"})
        assert isinstance(worker.voice, LocalSpeech)
        assert isinstance(worker.renderer, FrameRenderer)
        assert "k" not in repr(worker.planner.responses)


def test_service_entry_keeps_the_unconfigured_worker_by_default():
    from cunyanimate_api.__main__ import configured_worker
    assert configured_worker({}) is None
    with pytest.raises(SystemExit):
        configured_worker({"CUNYANIMATE_WORKER": "fake"})
    with pytest.raises(SystemExit, match="Live worker not started"):
        configured_worker({"CUNYANIMATE_WORKER": "live"})
    assert os.environ.get("CUNYANIMATE_WORKER") is None


def test_board_states_only_change_when_the_board_changes():
    timeline = {"totalFrames": 10, "segments": [{"startFrame": 0, "frames": 6}, {"startFrame": 6, "frames": 4}]}
    lecture = {"segments": [
        {"board": [{"chalk": "a", "at": 0, "dur": 1}, {"chalk": "b", "at": 3, "dur": 2}]},
        {"board": [{"stroke": "box", "at": 0, "dur": 1}]},
    ]}
    assert board_states(timeline, lecture) == [
        (0, (1.0, 0.0, 0.0)), (3, (1.0, 0.5, 0.0)), (4, (1.0, 1.0, 0.0)), (6, (0.0, 0.0, 1.0)),
    ]


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("ffmpeg")
                    or not Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").is_file(),
                    reason="macOS, Chrome and ffmpeg required")
def test_frame_renderer_produces_a_validated_lesson(tmp_path):
    from services.generation.ca304.worker import render_storyboard
    from services.generation.service_worker import DEFAULT_BROWSER, SERVICE_LIMITS
    storyboard = FixtureStoryboardPlanner().plan(evidence_fixture(), evidence_fixture()["question"], OutputBudget())
    manifest = render_storyboard(storyboard, tmp_path, FakeVoice([(76_000, []), (84_000, [])]),
                                 FrameRenderer(Path(DEFAULT_BROWSER)), limits=SERVICE_LIMITS)
    assert (manifest.parent / "lesson.mp4").stat().st_size > 0
