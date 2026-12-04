"""CA-503: media pipeline order and failure propagation.

Two layers. (1) Service level: a failure injected at each stage stops every later stage and publishes
nothing. (2) Worker level: the real CA-304 `render_storyboard` runs on the CA-204 fixture storyboard
with a deterministic voice and renderer, so the script validation, audio measurement and toolkit
handoff order can be checked without a provider, network, ffmpeg or ffprobe. Media validation
(`validate_staged`) needs ffprobe and is replaced by a no-op here; the real one runs in the generation suite
where ffmpeg exists. The production adapter that connects these to the job manager is pending CA-504.
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.generation.ca204.fixtures import FixtureStoryboardPlanner, evidence_fixture  # noqa: E402
from services.generation.ca204.storyboard import OutputBudget  # noqa: E402
from services.generation.ca304 import worker as ca304_worker  # noqa: E402
from services.generation.ca304.audio import write_pcm  # noqa: E402
from services.generation.ca304.worker import render_storyboard  # noqa: E402

from cunyanimate_api.jobs import STAGES

from .ca503_support import build, cfg, media_dirs, new_job, profile, query, status, SpyWorker, video_count  # noqa: F401
from .ca503_support import SCOPE_A  # noqa: F401
from .test_documents import activate
from .test_jobs import stage_log
from .test_previews import seed
from cunyanimate_api.fake_worker import FakeWorker


# ---- service level: failure at a stage stops later stages --------------------------------------

@pytest.mark.parametrize("stage,code", [
    ("planning", "script_invalid"), ("synthesis", "narration_failed"), ("timing", "worker_failed"),
    ("rendering", "render_failed"), ("validation", "output_invalid"),
])
def test_failure_at_a_stage_never_reaches_later_stages(cfg, stage, code):
    app, client, manager, worker = build(cfg, FakeWorker(fail_at=stage, fail_code=code))
    activate(client, "acct-1", "scope-1")
    seed(client)
    job_id = new_job(client)
    assert manager.run_one() is True
    body = client.get(f"/v1/jobs/{job_id}", headers={"Authorization": "Bearer test-token-not-a-secret", "X-Account-Scope": "scope-1"}).get_json()
    assert body["state"] == "failed" and body["error"]["code"] == code
    reached = STAGES[: STAGES.index(stage) + 1]
    assert stage_log(cfg, job_id) == list(reached)  # no later stage was entered
    assert video_count(cfg) == 0 and media_dirs(cfg) == {"videos": [], "staging": [], "work": []}
    manager.shutdown()


# ---- worker level: order, measured timeline, provider failure ---------------------------------

class Voice:
    name = "synthetic test voice"

    def __init__(self, log, fail_on=None):
        self.log, self.fail_on, self.n = log, fail_on, 0

    def synthesize(self, text, path, checkpoint):
        self.n += 1
        self.log.append("voice")
        if self.fail_on == self.n:
            raise RuntimeError("injected provider failure with private details")
        write_pcm(path, b"\0\0" * (48_000 + 6_000 * self.n))
        return []


class Renderer:
    def __init__(self, log, fail=False):
        self.log, self.fail, self.timeline, self.narration_bytes = log, fail, None, None

    def render(self, workspace, checkpoint):
        self.log.append("render")
        self.timeline = json.loads((workspace / "timeline.json").read_text())
        self.narration_bytes = (workspace / "narration.wav").stat().st_size
        if self.fail:
            raise RuntimeError("injected toolkit failure")
        (workspace / "lesson.mp4").write_bytes(b"fixture")


@pytest.fixture
def storyboard():
    evidence = evidence_fixture()
    return FixtureStoryboardPlanner().plan(evidence, evidence["question"], OutputBudget()).to_dict()


@pytest.fixture(autouse=True)
def no_ffprobe(monkeypatch):
    monkeypatch.setattr(ca304_worker, "validate_staged", lambda *a, **k: None)


def test_script_is_validated_before_audio_and_toolkit_gets_the_measured_timeline(storyboard, tmp_path):
    log, stages = [], []
    renderer = Renderer(log)
    path = render_storyboard(storyboard, tmp_path, Voice(log), renderer, progress=stages.append)
    assert stages == ["synthesizing", "timing", "rendering", "validating"]
    assert log.index("render") > max(i for i, e in enumerate(log) if e == "voice")  # all audio first
    scenes = len(storyboard["scenes"])
    assert log.count("voice") >= scenes and log[-1] == "render"
    # The timeline handed to the toolkit comes from the measured audio, not from the script.
    segments = renderer.timeline["segments"]
    assert segments[0]["startFrame"] == 0 and len(segments) == scenes
    assert renderer.timeline["total_samples"] == (renderer.narration_bytes - 44) // 2 == sum(
        s["end_sample"] - s["start_sample"] for s in json.loads(path.read_text())["scenes"])
    assert sum(s["frames"] for s in segments) == renderer.timeline["totalFrames"]


@pytest.mark.parametrize("change", ["no_scenes", "unknown_citation", "bad_source_page"])
def test_invalid_script_stops_before_any_audio_or_render(storyboard, tmp_path, change):
    if change == "no_scenes":
        storyboard["scenes"] = []
    elif change == "unknown_citation":
        storyboard["scenes"][0]["citation_ids"] = ["not-a-source"]
    else:
        next(iter(storyboard["sources"].values()))["page"] = 0
    log = []
    with pytest.raises(ValueError):
        render_storyboard(storyboard, tmp_path, Voice(log), Renderer(log))
    assert log == [] and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("failing_call", [1, 2])
def test_voice_failure_stops_before_the_toolkit_and_cleans_up(storyboard, tmp_path, failing_call):
    log, stages = [], []
    renderer = Renderer(log)
    with pytest.raises(RuntimeError):
        render_storyboard(storyboard, tmp_path, Voice(log, fail_on=failing_call), renderer, progress=stages.append)
    assert renderer.timeline is None and "render" not in log
    assert stages == ["synthesizing"] and list(tmp_path.iterdir()) == []


def test_toolkit_failure_stops_before_validation_and_leaves_no_output(storyboard, tmp_path):
    log, stages = [], []
    with pytest.raises(RuntimeError):
        render_storyboard(storyboard, tmp_path, Voice(log), Renderer(log, fail=True), progress=stages.append)
    assert stages == ["synthesizing", "timing", "rendering"]
    assert list(tmp_path.iterdir()) == []
