from copy import deepcopy
import json
from pathlib import Path
import shutil

import pytest

from services.generation.ca204.storyboard import FrozenStoryboard, OutputBudget
from services.generation.ca304.audio import read_pcm
from services.generation.ca304.limits import WorkerLimits
from services.generation.ca504 import __main__ as benchmark
from services.generation.ca504 import edge_speech
from services.generation.ca504.corpus import REFERENCES, evidence_for, fixture_plan
from services.generation.ca504.metrics import summarize
from services.generation.ca504.review import reference_checks


def test_fixture_lessons_freeze_with_the_expected_physical_pages():
    for case, page in (("stack", 3), ("rectangle", 2)):
        evidence = evidence_for(case)
        storyboard = fixture_plan(case, evidence, OutputBudget())
        assert isinstance(storyboard, FrozenStoryboard)
        assert {source["page"] for source in storyboard.to_dict()["sources"].values()} == {page}
        assert REFERENCES[case]["claims"]


def test_retry_cost_includes_every_attempt_and_latency_includes_time_to_retry():
    def attempt(submission, number, latency, cost_requests=1):
        return {
            "id": f"{submission}-{number}", "submission": submission, "attempt": number,
            "status": "completed" if latency is not None else "failed",
            "failure": None if latency is not None else "test_failure", "submission_seconds": latency,
            "toolkit_render_seconds": 1.0 if latency is not None else None,
            "openai": {"requests": cost_requests}, "speech": {"requests": cost_requests},
        }

    rows = [attempt("A", 1, 3), attempt("B", 1, None), attempt("B", 2, 12),
            attempt("C", 1, None), attempt("C", 2, None)]
    costs = {
        row["id"]: {"openai_usd": "0.02", "speech_usd": "0.01", "kind": "estimate", "basis": "fixture"}
        for row in rows
    }
    result = summarize(rows, costs)
    assert result["submissions"] == 3
    assert result["completion_rate"] == 2 / 3
    assert result["failed_attempts"] == 3
    assert result["retry_attempts"] == 2
    assert result["submission_to_playable_seconds"] == {"n": 2, "min": 3, "p50": 3, "p95": 12, "max": 12}
    assert result["spend_usd"] == "0.15"
    assert result["openai_spend_usd"] == "0.10"
    assert result["speech_spend_usd"] == "0.05"
    assert result["failed_attempt_spend_usd"] == "0.09"
    assert result["retry_attempt_spend_usd"] == "0.06"
    assert result["cost_per_completed_video_usd"] == "0.075"
    assert result["cost_basis"] == "estimate"

    costs.pop("C-1")
    result = summarize(rows, costs)
    assert result["cost_basis"] == "incomplete"
    assert result["cost_per_completed_video_usd"] is None
    assert result["failed_attempt_spend_usd"] is None
    assert result["attempts_missing_cost"] == ["C-1"]


def test_no_provider_fixture_cost_is_zero_even_with_failures():
    rows = [{
        "id": "stack-1-attempt-1", "submission": "stack-1", "attempt": 1, "status": "failed",
        "failure": "test_failure", "submission_seconds": None, "toolkit_render_seconds": None,
        "openai": {"requests": 0}, "speech": {"requests": 0},
    }]
    result = summarize(rows)
    assert result["spend_usd"] == "0"
    assert result["failed_attempt_spend_usd"] == "0"
    assert result["cost_per_completed_video_usd"] is None
    assert result["submission_to_playable_seconds"] is None


def test_free_edge_speech_records_usage_without_requiring_speech_cost_evidence():
    row = {
        "id": "stack-1-attempt-1", "submission": "stack-1", "attempt": 1, "status": "completed",
        "failure": None, "submission_seconds": 4, "toolkit_render_seconds": 1,
        "openai": {"requests": 0}, "speech": {"requests": 2, "billable": False},
    }
    assert summarize([row])["cost_per_completed_video_usd"] == "0"
    assert summarize([row])["cost_basis"] == "free_speech"
    row["openai"]["requests"] = 1
    assert summarize([row])["cost_basis"] == "incomplete"
    costs = {row["id"]: {"openai_usd": "0.02", "kind": "billed", "basis": "fixture"}}
    assert summarize([row], costs)["cost_per_completed_video_usd"] == "0.02"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is required to decode Edge audio")
def test_edge_speech_decodes_and_replaces_the_reused_cue_clip(tmp_path, monkeypatch):
    fixture = Path(__file__).resolve().parents[1] / "ca104" / "fixtures" / "01_push.mp3"

    def download_fixture(_download, args, timeout, checkpoint):
        checkpoint()
        shutil.copyfile(fixture, args[2])

    monkeypatch.setattr(edge_speech, "run_provider", download_fixture)
    destination = tmp_path / "scene.cue.wav"
    voice = edge_speech.EdgeSpeech()
    for text in ("First cue.", "Second cue."):
        assert voice.synthesize(text, destination, lambda: None) == []
        assert read_pcm(destination)
        assert list(tmp_path.iterdir()) == [destination]


def test_reference_check_flags_wrong_page_and_caption_offset(tmp_path):
    evidence = evidence_for("stack")
    source = {key: value for key, value in evidence["excerpts"][0].items() if key != "text"}
    manifest = {
        "sample_rate": 24_000, "total_samples": 48_000, "sources": {"ref": source},
        "scenes": [{
            "id": "push", "citation_ids": ["ref"],
            "cues": [{"id": "push-a", "start_sample": 2_400, "end_sample": 36_000}],
        }],
    }
    vtt = tmp_path / "lesson.vtt"
    caption = "WEBVTT\n\npush-a\n00:00:00.100 --> 00:00:01.500\nPush A.\n"
    vtt.write_text(caption, encoding="utf-8")
    assert reference_checks(evidence, manifest, vtt) == []

    wrong_page = deepcopy(manifest)
    wrong_page["sources"]["ref"]["page"] = 1
    assert "unapproved page 1" in reference_checks(evidence, wrong_page, vtt)[0]

    vtt.write_text(caption.replace("00:00:00.100", "00:00:00.400"), encoding="utf-8")
    assert "timestamps differ" in reference_checks(evidence, manifest, vtt)[0]


def test_latency_stops_when_validated_worker_output_is_available(tmp_path, monkeypatch):
    now = 12

    def render(frozen, profile, voice, renderer, *, progress, limits):
        nonlocal now
        for stage in ("synthesizing", "timing", "rendering", "validating"):
            now += 1
            progress(stage)
        now += 2
        path = profile / "source-manifest.json"
        path.write_text(json.dumps({"render_seconds": 1, "artifacts": {"captions": "lesson.vtt"}}))
        return path

    def review(*_):
        nonlocal now
        now += 20
        return []

    monkeypatch.setattr(benchmark, "monotonic", lambda: now)
    monkeypatch.setattr(benchmark, "render_storyboard", render)
    monkeypatch.setattr(benchmark, "reference_checks", review)
    result = benchmark.run_attempt(
        "stack", "stack-1", 1, 10, tmp_path, None, OutputBudget(), WorkerLimits(), None, None, None,
    )
    assert result["status"] == "completed"
    assert result["submission_seconds"] == 8
    assert result["stage_seconds"]["validating"] == 2
    assert now == 38
