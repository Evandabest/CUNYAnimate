"""Trial run-record format (JSON lines) and its validation.

One row is one logical submission (a run). If the run needed retries, `retry_count` says how
many and `started_at` stays at the first attempt, so elapsed time includes the retries.
Rows are an allowlist: unknown keys are rejected so question text, excerpts, account IDs and
paths cannot slip in. Question text is never stored, only `question_id`.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

MODES = ("controlled_synthetic", "live")
TRIAL_TYPES = ("cold_start", "subsequent", "interrupted")
RESULTS = ("completed", "failed", "canceled", "interrupted")
STAGES = ("planning", "synthesis", "timing", "rendering", "validation", "publication", "playback", "unknown")
INTERRUPT_STAGES = ("synthesis", "rendering")

_SHA1 = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_SECRETISH = re.compile(r"key|token|secret|password|credential|account|email|path", re.I)

TOP = {"run_id", "mode", "trial_type", "candidate", "environment", "question_id", "started_at", "finished_at",
       "result", "failure_stage", "failure_code", "assistance_needed", "retry_count", "captions_loaded",
       "sources_loaded", "recovery"}
ENV = {"machine_model", "os_build", "toolkit", "provider"}
RECOVERY = {"first_visible_state", "retry_possible", "retry_outcome", "job_state", "media_state", "recovered",
            "interrupt_stage"}


class RecordError(ValueError):
    pass


def _need(cond: bool, msg: str) -> None:
    if not cond:
        raise RecordError(msg)


def _ts(value, name: str) -> datetime:
    _need(isinstance(value, str), f"{name} must be an ISO timestamp")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise RecordError(f"{name} must be an ISO timestamp") from None
    _need(dt.tzinfo is not None, f"{name} needs a timezone")
    return dt


def _short(value, name: str, limit: int = 80) -> None:
    _need(isinstance(value, str) and 0 < len(value) <= limit and "/" not in value and "\\" not in value,
          f"{name} must be a short string without path separators")


def validate(row: dict) -> dict:
    _need(isinstance(row, dict), "row must be an object")
    _need(set(row) == TOP, f"unexpected or missing keys: {sorted(set(row) ^ TOP)}")
    _need(isinstance(row["run_id"], str) and _ID.match(row["run_id"]), "run_id must be a short slug")
    _need(row["mode"] in MODES, "mode")
    _need(row["trial_type"] in TRIAL_TYPES, "trial_type")
    _need(isinstance(row["question_id"], str) and _ID.match(row["question_id"]), "question_id must be a short slug")

    cand = row["candidate"]
    _need(isinstance(cand, dict) and set(cand) == {"commit_sha", "installer_sha256"}, "candidate keys")
    _need(isinstance(cand["commit_sha"], str) and _SHA1.match(cand["commit_sha"]), "commit_sha must be 40 hex")
    _need(cand["installer_sha256"] == "none" or (isinstance(cand["installer_sha256"], str)
                                                 and _SHA256.match(cand["installer_sha256"])),
          "installer_sha256 must be 64 hex or 'none'")
    if row["mode"] == "live":
        _need(cand["installer_sha256"] != "none", "live rows need an installer SHA-256")

    env = row["environment"]
    _need(isinstance(env, dict) and set(env) == ENV, "environment keys")
    for key in ("machine_model", "os_build", "toolkit"):
        _short(env[key], f"environment.{key}")
    _need(isinstance(env["provider"], dict), "environment.provider must be an object")
    for k, v in env["provider"].items():
        _need(not _SECRETISH.search(k), f"environment.provider key '{k}' looks secret")
        _need(isinstance(v, (str, int, float, bool)) and (not isinstance(v, str) or len(v) <= 80),
              "provider values must be short scalars")

    start, end = _ts(row["started_at"], "started_at"), _ts(row["finished_at"], "finished_at")
    _need(end >= start, "finished_at before started_at")

    _need(row["result"] in RESULTS, "result")
    if row["result"] == "completed":
        _need(row["failure_stage"] is None and row["failure_code"] is None, "completed rows have no failure")
    else:
        _need(row["failure_stage"] in STAGES, "failure_stage required for non-completed rows")
        _need(row["failure_code"] is None or (isinstance(row["failure_code"], str) and _ID.match(row["failure_code"])),
              "failure_code")
    _need(isinstance(row["assistance_needed"], bool), "assistance_needed")
    _need(isinstance(row["retry_count"], int) and not isinstance(row["retry_count"], bool) and row["retry_count"] >= 0,
          "retry_count")
    for key in ("captions_loaded", "sources_loaded"):
        _need(isinstance(row[key], bool), key)
        _need(row["result"] == "completed" or not row[key], f"{key} only for completed rows")

    rec = row["recovery"]
    if row["trial_type"] == "interrupted":
        _need(isinstance(rec, dict) and set(rec) == RECOVERY, "interrupted rows need a full recovery block")
        _need(rec["interrupt_stage"] in INTERRUPT_STAGES, "recovery.interrupt_stage")
        for key in ("first_visible_state", "retry_outcome", "job_state"):
            _short(rec[key], f"recovery.{key}")
        _need(isinstance(rec["media_state"], dict) and all(isinstance(v, (int, str, bool)) for v in rec["media_state"].values()),
              "recovery.media_state")
        _need(isinstance(rec["retry_possible"], bool) and isinstance(rec["recovered"], bool), "recovery flags")
    else:
        _need(rec is None, "only interrupted rows carry a recovery block")
    return row


def elapsed_seconds(row: dict) -> float:
    return (_ts(row["finished_at"], "finished_at") - _ts(row["started_at"], "started_at")).total_seconds()


def read(path: str | Path) -> list[dict]:
    rows, seen = [], set()
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = validate(json.loads(line))
        except (RecordError, json.JSONDecodeError) as exc:
            raise RecordError(f"line {n}: {exc}") from None
        _need(row["run_id"] not in seen, f"line {n}: duplicate run_id")
        seen.add(row["run_id"])
        rows.append(row)
    return rows


def write(path: str | Path, rows: list[dict]) -> None:
    ids = [r["run_id"] for r in rows]
    _need(len(ids) == len(set(ids)), "duplicate run_id")
    Path(path).write_text("".join(json.dumps(validate(r), sort_keys=True) + "\n" for r in rows), encoding="utf-8")
