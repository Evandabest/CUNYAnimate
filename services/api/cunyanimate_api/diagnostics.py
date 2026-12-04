"""Generation diagnostics derived from durable job rows (CA-503).

There is no separate event store. Events are computed on demand from the
`jobs` and `job_stage_log` tables, so they cannot drift from job state and add
no schema change. Every field is allowlisted:

    event_id          opaque hash of the job ID (the raw job ID is never emitted)
    kind              start | stage | complete
    stage             one of jobs.STAGES
    at                ISO timestamp of the start event
    elapsed_ms        integer milliseconds (stage and complete events)
    result            ok | failed | canceled | completed (stage and complete events)
    failure_category  a fixed code from jobs.SAFE_ERRORS or jobs.CANCEL_REASONS, else 'other'

No account, course, question, excerpt, path, prompt or credential is read.

Completion rate: completed / (completed + failed + canceled), counting only
jobs that started running. Jobs canceled while still queued never started and
are excluded. Jobs still running are reported as `unfinished` and excluded.
The event shape is provisional pending agreement with lanes A and D.
"""

from __future__ import annotations

import hashlib
from datetime import datetime

from .config import AppConfig
from .db import connect
from .jobs import CANCEL_REASONS, SAFE_ERRORS, STAGES

_CATEGORIES = frozenset(SAFE_ERRORS) | frozenset(CANCEL_REASONS)


def event_id(job_id: str) -> str:
    return "evt_" + hashlib.sha256(b"cunyanimate-diagnostics:" + job_id.encode("utf-8")).hexdigest()[:16]


def _ms(start: str, end: str) -> int:
    return max(0, round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() * 1000))


def events(config: AppConfig) -> list[dict]:
    conn = connect(config.db_path)
    try:
        jobs = conn.execute(
            "SELECT job_id, state, started_at, finished_at, error_code, cancel_reason FROM jobs "
            "WHERE started_at IS NOT NULL ORDER BY started_at, rowid"
        ).fetchall()
        logs = conn.execute("SELECT job_id, stage_detail, at FROM job_stage_log ORDER BY id").fetchall()
    finally:
        conn.close()
    by_job: dict[str, list[tuple[str, str]]] = {}
    for job_id, stage, at in logs:
        by_job.setdefault(job_id, []).append((stage, at))
    out: list[dict] = []
    for job_id, state, started, finished, error_code, cancel_reason in jobs:
        eid = event_id(job_id)
        category = None
        if state == "failed":
            category = error_code if error_code in _CATEGORIES else "other"
        elif state == "canceled":
            category = cancel_reason if cancel_reason in _CATEGORIES else "other"
        stages = [(s, at) for s, at in by_job.get(job_id, []) if s in STAGES]
        out.append({"event_id": eid, "kind": "start", "stage": "planning", "at": started})
        for index, (stage, at) in enumerate(stages):
            last = index == len(stages) - 1
            if last and finished is None:
                continue  # still running: no duration yet
            end = finished if last else stages[index + 1][1]
            result = "ok" if not last or state == "completed" else ("failed" if state == "failed" else "canceled")
            out.append({"event_id": eid, "kind": "stage", "stage": stage,
                        "elapsed_ms": _ms(at, end), "result": result,
                        "failure_category": category if result not in ("ok",) else None})
        if finished is not None:
            out.append({"event_id": eid, "kind": "complete", "stage": stages[-1][0] if stages else "planning",
                        "elapsed_ms": _ms(started, finished), "result": state, "failure_category": category})
    return out


def summarize(config: AppConfig) -> dict:
    """Aggregate completion rate, failure categories and per-stage durations."""
    evs = events(config)
    started = {e["event_id"] for e in evs if e["kind"] == "start"}
    done = [e for e in evs if e["kind"] == "complete"]
    counts = {name: sum(1 for e in done if e["result"] == name) for name in ("completed", "failed", "canceled")}
    finished = len(done)
    categories: dict[str, int] = {}
    for e in done:
        if e["failure_category"]:
            categories[e["failure_category"]] = categories.get(e["failure_category"], 0) + 1
    durations: dict[str, list[int]] = {}
    for e in evs:
        if e["kind"] == "stage":
            durations.setdefault(e["stage"], []).append(e["elapsed_ms"])
    return {
        "started": len(started), "unfinished": len(started) - finished, **counts,
        "completion_rate": (counts["completed"] / finished) if finished else None,
        "failure_categories": dict(sorted(categories.items())),
        "stage_ms": {stage: {"count": len(v), "mean": sum(v) / len(v), "max": max(v)}
                     for stage, v in sorted(durations.items(), key=lambda kv: STAGES.index(kv[0]))},
    }
