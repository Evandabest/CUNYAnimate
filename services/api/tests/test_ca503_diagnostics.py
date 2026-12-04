"""CA-503: generation diagnostics. Known outcomes and timestamps in, events and aggregates out, no sensitive data."""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from cunyanimate_api import diagnostics
from cunyanimate_api.fake_worker import FakeWorker

from .ca503_support import (B_MARKER, EXCERPT_MARKER, QUESTION, SCOPE_A, SpyWorker, build, cfg, hdr, join, new_job,  # noqa: F401
                            profile, query, rows, run_in_thread, svc)
from .conftest import TOKEN

T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
STAGE_ORDER = ["planning", "synthesis", "timing", "rendering", "validation"]


def retime(cfg, job_id, offsets, finished):
    """Set deterministic timestamps: stage k began `offsets[k]` seconds after T0, the job ended at `finished`."""
    conn = sqlite3.connect(cfg.db_path)
    ids = [r[0] for r in conn.execute("SELECT id FROM job_stage_log WHERE job_id = ? ORDER BY id", (job_id,))]
    assert len(ids) == len(offsets), (len(ids), offsets)
    for row_id, off in zip(ids, offsets):
        conn.execute("UPDATE job_stage_log SET at = ? WHERE id = ?", ((T0 + timedelta(seconds=off)).isoformat(), row_id))
    end = None if finished is None else (T0 + timedelta(seconds=finished)).isoformat()
    conn.execute("UPDATE jobs SET started_at = ?, finished_at = ? WHERE job_id = ?",
                 ((T0 + timedelta(seconds=offsets[0])).isoformat(), end, job_id))
    conn.commit()
    conn.close()


def make_outcomes(client, manager, worker, cfg):
    """J1 completed, J2 failed at synthesis, J3 canceled at rendering, J4 canceled while queued, J5 still running."""
    j1 = new_job(client)
    manager.run_one()
    worker.fail_at, worker.fail_code = "synthesis", "narration_failed"
    j2 = new_job(client)
    manager.run_one()
    worker.fail_at, worker.block_at, worker.honor_cancel = None, "rendering", False
    j3 = new_job(client)
    t = run_in_thread(manager)
    assert worker.entered.wait(10)
    assert client.post(f"/v1/jobs/{j3}/cancel", headers=hdr()).status_code == 200
    worker.release.set()
    join(t)
    worker.entered.clear(), worker.release.clear()
    j4 = new_job(client)
    assert client.post(f"/v1/jobs/{j4}/cancel", headers=hdr()).status_code == 200
    worker.block_at = "synthesis"
    j5 = new_job(client)
    t5 = run_in_thread(manager)
    assert worker.entered.wait(10)
    retime(cfg, j1, [0, 2, 5, 6, 20], 21)
    retime(cfg, j2, [0, 1], 4)
    retime(cfg, j3, [0, 1, 3, 4], 10)
    retime(cfg, j5, [0, 1], None)
    return (j1, j2, j3, j4, j5), t5


def test_events_carry_stage_duration_result_and_category_and_the_rate_is_computable(svc, cfg):
    app, client, manager, worker = svc
    (j1, j2, j3, j4, j5), t5 = make_outcomes(client, manager, worker, cfg)
    evs = diagnostics.events(cfg)
    by = lambda job, kind: [e for e in evs if e["event_id"] == diagnostics.event_id(job) and e["kind"] == kind]  # noqa: E731
    # J4 never started, so it has no events at all.
    assert not [e for e in evs if e["event_id"] == diagnostics.event_id(j4)]
    assert [e["stage"] for e in by(j1, "stage")] == STAGE_ORDER
    assert [e["elapsed_ms"] for e in by(j1, "stage")] == [2000, 3000, 1000, 14000, 1000]
    assert {e["result"] for e in by(j1, "stage")} == {"ok"}
    assert by(j1, "complete") == [{"event_id": diagnostics.event_id(j1), "kind": "complete", "stage": "validation",
                                   "elapsed_ms": 21000, "result": "completed", "failure_category": None}]
    assert [(e["stage"], e["elapsed_ms"], e["result"], e["failure_category"]) for e in by(j2, "stage")] == [
        ("planning", 1000, "ok", None), ("synthesis", 3000, "failed", "narration_failed")]
    assert by(j2, "complete")[0]["result"] == "failed" and by(j2, "complete")[0]["failure_category"] == "narration_failed"
    done3 = by(j3, "complete")[0]
    assert (done3["result"], done3["failure_category"], done3["stage"], done3["elapsed_ms"]) == ("canceled", "user", "rendering", 10000)
    assert [e["stage"] for e in by(j5, "stage")] == ["planning"] and not by(j5, "complete")  # the open stage has no duration yet
    assert len(by(j5, "start")) == 1

    summary = diagnostics.summarize(cfg)
    assert (summary["started"], summary["completed"], summary["failed"], summary["canceled"], summary["unfinished"]) == (4, 1, 1, 1, 1)
    assert summary["completion_rate"] == pytest.approx(1 / 3)  # started jobs that finished; queued-then-canceled excluded
    assert summary["failure_categories"] == {"narration_failed": 1, "user": 1}
    assert summary["stage_ms"]["planning"] == {"count": 4, "mean": pytest.approx((2000 + 1000 + 1000 + 1000) / 4), "max": 2000}
    assert summary["stage_ms"]["rendering"] == {"count": 2, "mean": pytest.approx((14000 + 6000) / 2), "max": 14000}
    worker.release.set()
    join(t5)


def test_events_and_summary_contain_no_sensitive_fixture_markers(svc, cfg):
    app, client, manager, worker = svc
    (j1, j2, j3, j4, j5), t5 = make_outcomes(client, manager, worker, cfg)
    worker.release.set()
    join(t5)
    snapshot_ids = [r[0] for r in rows(cfg, "SELECT snapshot_id FROM evidence_snapshots")]
    preview_ids = [r[0] for r in rows(cfg, "SELECT preview_id FROM jobs")]
    blob = json.dumps(diagnostics.events(cfg)) + json.dumps(diagnostics.summarize(cfg))
    forbidden = [QUESTION, EXCERPT_MARKER, B_MARKER, TOKEN, SCOPE_A, "acct-1", "course-1", "stack-lecture", "rev-a1",
                 str(cfg.app_data_dir), "/media/", ".mp4", ".vtt", "Bearer", "OPENAI", "AZURE", *map(str, (j1, j2, j3, j4, j5)),
                 *snapshot_ids, *preview_ids]
    for item in forbidden:
        assert item not in blob, item
    allowed = {"event_id", "kind", "stage", "at", "elapsed_ms", "result", "failure_category"}
    for e in diagnostics.events(cfg):
        assert set(e) <= allowed and e["event_id"].startswith("evt_") and len(e["event_id"]) == 20
        assert e["kind"] in ("start", "stage", "complete") and e["stage"] in STAGE_ORDER


def test_event_ids_are_opaque_stable_and_unique(svc, cfg):
    app, client, manager, worker = svc
    ids = [new_job(client) for _ in range(2)]
    assert len({diagnostics.event_id(i) for i in ids}) == 2
    assert all(i not in diagnostics.event_id(i) for i in ids)
    assert diagnostics.event_id(ids[0]) == diagnostics.event_id(ids[0])


def test_unknown_error_codes_are_reported_as_other_and_never_echoed(svc, cfg):
    app, client, manager, worker = svc
    job_id = new_job(client)
    manager.run_one()
    conn = sqlite3.connect(cfg.db_path)
    conn.execute("UPDATE jobs SET state = 'failed', error_code = ? WHERE job_id = ?", (f"{cfg.app_data_dir}/x {QUESTION}", job_id))
    conn.commit(), conn.close()
    done = [e for e in diagnostics.events(cfg) if e["kind"] == "complete"][0]
    assert done["failure_category"] == "other"
    assert QUESTION not in json.dumps(diagnostics.events(cfg))


def test_interrupted_job_is_reported_as_a_failed_completion_after_restart(svc, cfg):
    app, client, manager, worker = svc
    worker.block_at, worker.honor_cancel = "synthesis", False
    job_id = new_job(client)
    t = run_in_thread(manager)
    assert worker.entered.wait(10)
    build(cfg, SpyWorker())  # a restart reconciles the running job as interrupted
    done = [e for e in diagnostics.events(cfg) if e["kind"] == "complete"]
    assert len(done) == 1 and done[0]["result"] == "failed" and done[0]["failure_category"] == "job_interrupted"
    assert done[0]["stage"] == "synthesis"
    assert diagnostics.summarize(cfg)["completion_rate"] == 0
    worker.release.set()
    join(t)


def test_no_jobs_means_no_rate(cfg):
    build(cfg, SpyWorker())
    assert diagnostics.events(cfg) == []
    assert diagnostics.summarize(cfg)["completion_rate"] is None
