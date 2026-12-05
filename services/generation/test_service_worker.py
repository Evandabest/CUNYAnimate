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
    stages, reported = [], []
    workspace = tmp_path / "job"
    workspace.mkdir()
    ctx = WorkerContext(
        job_id="job-1", snapshot=evidence_fixture(), origin_links={}, workspace=workspace,
        cancel=cancel or threading.Event(), progress=stages.append, fraction=reported.append,
    )
    ctx.reported = reported
    return ctx, stages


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
    assert ctx.reported == [0.5, 1.0]  # CA-707: one report per narrated scene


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
    reported = []
    manifest = render_storyboard(storyboard, tmp_path, FakeVoice([(76_000, []), (84_000, [])]),
                                 FrameRenderer(Path(DEFAULT_BROWSER)), limits=SERVICE_LIMITS, fraction=reported.append)
    assert (manifest.parent / "lesson.mp4").stat().st_size > 0
    rendering = reported[2:]  # after the two narration reports
    assert rendering == sorted(rendering) and rendering[-1] == 1.0 and len(rendering) > 2


@pytest.mark.skipif(sys.platform != "darwin"
                    or not Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome").is_file(),
                    reason="macOS and Chrome required")
def test_board_text_is_fitted_inside_boxes_and_above_arrows(tmp_path):
    # CA-703: the regression labels from the divisible-by-three lesson.
    import tempfile
    from services.generation.ca304.frames import ChromePipe, board_page
    from services.generation.ca304.timeline import board_items
    visuals = [
        {"type": "labeled_diagram", "narration_cue_id": "a", "title": "Give every state a meaning",
         "labels": ["q0: remainder 0; start and accept", "q1: remainder 1", "q2: remainder 2",
                    "Check acceptance after the last bit"]},
        {"type": "state_transition", "narration_cue_id": "a", "before": "q1: remainder 1",
         "action": "Read 1: (2 × 1 + 1) mod 3 = 0", "after": "q0: remainder 0"},
    ]
    page = tmp_path / "board.html"
    page.write_text(board_page({"segments": [{"board": board_items(visuals, {"a": 0})}]}))
    scratch = Path(tempfile.mkdtemp(prefix="cunyanimate-frames-")).resolve()
    chrome = ChromePipe(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"), scratch / "profile", scratch)
    try:
        target = next(t for t in chrome.send("Target.getTargets", session=False)["targetInfos"] if t["type"] == "page")
        chrome.session = chrome.send("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True},
                                     session=False)["sessionId"]
        chrome.send("Page.navigate", {"url": page.resolve().as_uri()})
        for _ in range(40):
            ready = chrome.send("Runtime.evaluate", {"expression": "window.boardReady", "awaitPromise": True,
                                                     "returnByValue": True})["result"]
            if ready.get("type") == "number":
                break
        overlaps = chrome.send("Runtime.evaluate", {"returnByValue": True, "expression": """(() => {
            document.querySelectorAll('#svg > *').forEach(n => n.style.display = '');
            const boxes = [...document.querySelectorAll('rect')].map(r => r.getBoundingClientRect());
            const arrow = document.querySelector('line').getBoundingClientRect();
            const bad = [];
            for (const div of document.querySelectorAll('.chalk')) {
              const range = document.createRange(); range.selectNodeContents(div);
              const r = range.getBoundingClientRect();
              const box = boxes.find(b => r.left >= b.left - 1 && r.top >= b.top - 1 && r.left < b.right && r.top < b.bottom);
              if (box && (r.right > box.right + 1 || r.bottom > box.bottom + 1)) bad.push('box: ' + div.textContent);
              if (!box && r.left < arrow.right && r.right > arrow.left && r.top < arrow.top && r.bottom > arrow.top - 2) bad.push('arrow: ' + div.textContent);
            }
            return bad;
        })()"""})["result"]["value"]
    finally:
        chrome.close()
    assert overlaps == []


def test_planner_instructions_require_consistent_notation_and_checked_steps():
    # CA-704: reviewers saw q2 called accepting in one scene and q0 in the next.
    from services.generation.ca204.openai_planner import _instructions
    text = _instructions(OutputBudget())
    for rule in ("glossary", "verbatim", "check each value", "reread the whole storyboard", "about 40 characters"):
        assert rule in text
