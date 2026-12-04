"""CA-603 preparation: measurement sanity, repeatability and interruption (synthetic, no sleeps).

Every timestamp comes from hand-written rows or an injected counter clock. Nothing here is a
release-candidate result.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from reliability import calculate, fixtures, records, runner

CFG = json.loads(calculate.DEFAULT_THRESHOLDS.read_text())
T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
SHA = "a" * 40
ENV = {"machine_model": "TestMac1,1", "os_build": "TEST1", "toolkit": "none", "provider": {"worker": "fake"}}


def row(n, trial="subsequent", seconds=10.0, result="completed", mode="controlled_synthetic", stage=None, code=None,
        retries=0, captions=True, sources=True, recovery=None, qid="stack-p3"):
    ok = result == "completed"
    return {
        "run_id": f"r{n:03d}", "mode": mode, "trial_type": trial,
        "candidate": {"commit_sha": SHA, "installer_sha256": "none" if mode == "controlled_synthetic" else "b" * 64},
        "environment": json.loads(json.dumps(ENV)), "question_id": qid,
        "started_at": (T0 + timedelta(minutes=n)).isoformat(),
        "finished_at": (T0 + timedelta(minutes=n, seconds=seconds)).isoformat(),
        "result": result, "failure_stage": stage, "failure_code": code, "assistance_needed": False,
        "retry_count": retries, "captions_loaded": ok and captions, "sources_loaded": ok and sources,
        "recovery": recovery,
    }


def recovery(ok=True, stage="rendering"):
    return {"interrupt_stage": stage, "first_visible_state": "failed:job_interrupted", "retry_possible": ok,
            "retry_outcome": "completed" if ok else "failed", "job_state": "failed",
            "media_state": {"videos_after_restart": 0}, "recovered": ok}


def summary(rows):
    return calculate.summarize([records.validate(r) for r in rows], CFG)


# ---- measurement sanity -------------------------------------------------------------------------

def hand_rows():
    return [
        row(1, "cold_start", 10), row(2, "cold_start", 20),
        row(3, "cold_start", 5, "failed", stage="rendering", code="render_failed"),
        row(4, "subsequent", 30), row(5, "subsequent", 40, retries=1),
        row(6, "interrupted", 3, "interrupted", stage="synthesis", code="job_interrupted", recovery=recovery(True, "synthesis")),
        row(7, "interrupted", 3, "interrupted", stage="rendering", code="job_interrupted", recovery=recovery(False)),
    ]


def test_denominator_elapsed_time_retries_and_failures():
    r = summary(hand_rows())["modes"]["controlled_synthetic"]
    assert r["sample_counts"]["by_trial_type"] == {
        "cold_start": {"n": 3, "completed": 2}, "subsequent": {"n": 2, "completed": 2}, "interrupted": {"n": 2, "completed": 0}}
    # 4 successful of 5 submitted lessons. Interrupted runs are outside the denominator.
    assert r["completion"] == {"successful": 4, "submitted": 5, "rate": 0.8}
    # Elapsed seconds come from the timestamps, and the retried run keeps its full 40 s.
    assert r["latency"]["overall"]["raw_seconds"] == [10.0, 20.0, 30.0, 40.0]
    assert r["latency"]["overall"]["p50"] is None and r["latency"]["overall"]["p95"] is None  # n too small
    assert r["latency"]["cold_start"]["raw_seconds"] == [10.0, 20.0]  # the failed run's 5 s is excluded
    assert r["failures_by_stage"] == {"rendering/render_failed": 1}
    assert r["retries"] == {"rows_with_retries": 1, "total_retries": 1, "rows_needing_assistance": 0}
    assert r["recovery"]["n"] == 2 and r["recovery"]["recovered"] == 1 and r["recovery"]["rate"] == 0.5
    assert r["recovery"]["by_interrupt_stage"]["synthesis"] == {"n": 1, "recovered": 1}
    status = {t["id"]: t["status"] for t in r["thresholds"]}
    assert status["completion_all_repeat"] == "fail"
    assert status["playable_p95_seconds"] == "insufficient_samples"
    assert status["interruption_recovery_rate"] == "fail"


def test_nearest_rank_percentiles_when_the_sample_supports_them():
    r = summary([row(n, seconds=float(n)) for n in range(1, 21)])["modes"]["controlled_synthetic"]
    lat = r["latency"]["overall"]
    assert lat["n"] == 20 and lat["p50"] == 10.0 and lat["p95"] == 19.0  # ranks ceil(10) and ceil(19)
    assert {t["id"]: t["status"] for t in r["thresholds"]}["playable_p95_seconds"] == "pass"
    five = summary([row(n, seconds=float(n)) for n in range(1, 6)])["modes"]["controlled_synthetic"]["latency"]["overall"]
    assert five["p50"] == 3.0 and five["p95"] is None  # rank ceil(2.5) = 3


def test_p95_above_the_wave_05_limit_fails():
    rows = [row(n, seconds=10.0) for n in range(1, 19)] + [row(19, seconds=40.0), row(20, seconds=41.0)]
    r = summary(rows)["modes"]["controlled_synthetic"]
    assert r["latency"]["overall"]["p95"] == 40.0
    assert {t["id"]: t["status"] for t in r["thresholds"]}["playable_p95_seconds"] == "fail"


def test_modes_are_kept_apart_and_live_needs_an_installer_hash():
    rows = [row(1), row(2, mode="live"), row(3, mode="live", seconds=99.0)]
    s = summary(rows)
    assert set(s["modes"]) == {"controlled_synthetic", "live"}
    assert s["modes"]["live"]["completion"]["submitted"] == 2 and s["modes"]["controlled_synthetic"]["completion"]["submitted"] == 1
    bad = row(4, mode="live")
    bad["candidate"]["installer_sha256"] = "none"
    with pytest.raises(records.RecordError):
        records.validate(bad)


def test_records_reject_text_that_could_leak_and_duplicate_ids(tmp_path):
    leaky = row(1)
    leaky["question"] = fixtures.QUESTIONS["stack-p3"]
    with pytest.raises(records.RecordError):
        records.validate(leaky)
    secret = row(2)
    secret["environment"]["provider"] = {"api_key": "x"}
    with pytest.raises(records.RecordError):
        records.validate(secret)
    with pytest.raises(records.RecordError):
        records.write(tmp_path / "x.jsonl", [row(1), row(1)])
    wrong = row(3, "interrupted", 1, "interrupted", stage="rendering", code="job_interrupted")  # no recovery block
    with pytest.raises(records.RecordError):
        records.validate(wrong)


def test_cli_reads_jsonl_and_writes_markdown_and_json(tmp_path):
    records.write(tmp_path / "r.jsonl", hand_rows())
    assert calculate.main([str(tmp_path / "r.jsonl"), "--markdown", str(tmp_path / "s.md"),
                           "--json", str(tmp_path / "s.json"), "--label", "TEST LABEL"]) == 0
    md = (tmp_path / "s.md").read_text()
    assert "TEST LABEL" in md and "4 of 5 = 80.0%" in md and "10.0, 20.0, 30.0, 40.0" in md
    assert json.loads((tmp_path / "s.json").read_text())["modes"]["controlled_synthetic"]["completion"]["rate"] == 0.8


def test_roster_covers_the_required_trials():
    roster = json.loads((Path(runner.HERE) / "roster.json").read_text())
    assert set(roster["questions"]) == set(fixtures.QUESTIONS)
    types = {t["trial_type"] for t in roster["trials"]}
    assert types == set(records.TRIAL_TYPES)
    assert {t["interrupt_stage"] for t in roster["trials"] if t["trial_type"] == "interrupted"} == set(records.INTERRUPT_STAGES)
    assert max(t["repeats"] for t in roster["trials"] if t["trial_type"] == "subsequent") >= 3
    assert roster["questions"]["stack-p3"]["expected_source"]["page"] == 3


# ---- runner: repeatability and interruption ---------------------------------------------------------

def counter_clock():
    state = {"n": 0}

    def clock():
        state["n"] += 1
        return T0 + timedelta(seconds=state["n"])
    return clock


def run(tmp_path, trials):
    roster = json.loads((Path(runner.HERE) / "roster.json").read_text())
    roster["trials"] = trials
    return runner.run_roster(roster, tmp_path, clock=counter_clock(), environment=ENV,
                             candidate={"commit_sha": SHA, "installer_sha256": "none"}, batch="t")


def test_repeat_runs_of_one_success_case_are_consistent(tmp_path):
    rows = run(tmp_path, [
        {"id": "c", "trial_type": "cold_start", "question_id": "stack-p3", "repeats": 1},
        {"id": "s", "trial_type": "subsequent", "question_id": "stack-p3", "repeats": 4}])
    assert len(rows) == 5 and len({r["run_id"] for r in rows}) == 5
    assert {(r["result"], r["captions_loaded"], r["sources_loaded"], r["question_id"]) for r in rows} == {
        ("completed", True, True, "stack-p3")}
    assert all(r["mode"] == "controlled_synthetic" for r in rows)
    # The injected clock advances 1 s per reading and a run reads it twice, so each run takes 1 s.
    assert {records.elapsed_seconds(r) for r in rows} == {1.0}
    for r in rows:
        records.validate(r)


def test_cold_start_uses_a_clean_profile_each_time(tmp_path):
    rows = run(tmp_path, [{"id": "c", "trial_type": "cold_start", "question_id": "rect-p2", "repeats": 2}])
    assert [r["result"] for r in rows] == ["completed", "completed"]
    assert len(list(tmp_path.glob("profile-*"))) == 2


@pytest.mark.parametrize("stage", ["synthesis", "rendering"])
def test_interruption_is_recorded_as_recovered_only_when_verified(tmp_path, stage):
    rows = run(tmp_path, [{"id": "i", "trial_type": "interrupted", "question_id": "stack-p3",
                           "interrupt_stage": stage, "repeats": 1}])
    (r,) = rows
    rec = r["recovery"]
    assert r["result"] == "interrupted" and r["failure_code"] == "job_interrupted"
    assert rec["first_visible_state"] == "failed:job_interrupted" and rec["job_state"] == "failed"
    assert rec["retry_possible"] and rec["retry_outcome"] == "completed" and rec["recovered"] is True
    assert rec["media_state"] == {"videos_after_restart": 0, "leftover_dirs_after_restart": 0, "videos_after_retry": 1}
    records.validate(r)


def test_leftover_media_after_restart_blocks_the_recovered_flag(tmp_path, monkeypatch):
    calls = {"n": 0}
    real = runner.Profile.media_leftovers

    def leftovers(self):
        calls["n"] += 1
        return 1 if calls["n"] == 1 else real(self)  # the first check, right after restart, finds a stray directory

    monkeypatch.setattr(runner.Profile, "media_leftovers", leftovers)
    (r,) = run(tmp_path, [{"id": "i", "trial_type": "interrupted", "question_id": "rect-p2",
                           "interrupt_stage": "rendering", "repeats": 1}])
    assert r["recovery"]["recovered"] is False and r["recovery"]["media_state"]["leftover_dirs_after_restart"] == 1


def test_run_records_contain_no_question_text_or_paths(tmp_path):
    out = tmp_path / "out"
    assert runner.main(["--output-dir", str(out), "--batch", "t"]) == 0
    blob = (out / "records.jsonl").read_text() + (out / "summary.json").read_text() + (out / "summary.md").read_text()
    for text in fixtures.QUESTIONS.values():
        assert text not in blob
    assert fixtures.RECT_PAGE_2[:30] not in blob and "/Users/" not in blob and str(tmp_path) not in blob
    assert "not candidate results" in (out / "summary.md").read_text()
