"""Durable generation jobs (CA-403).

State machine (persisted):  queued -> running -> completed | failed | canceled,
and queued -> canceled. Terminal states never change. A retry is a new job.

Stages run in order and are logged in job_stage_log: planning, synthesis,
timing, rendering, validation. The job-status contract has no 'timing' value,
so timing is reported as 'synthesis' there and kept exact in stage_detail.

Publication policy: a job is published only through one transaction that
rechecks the account scope, the job state and the claim token, and writes the
video row and the terminal state together. Files are staged privately, moved
to media/videos/<video_id>/ and only then committed. Anything left without a
matching row is removed on startup (see reconcile). Nothing here logs
questions, excerpts or paths.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import sys
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from jsonschema import Draft202012Validator

from . import media, previews
from .config import AppConfig
from .db import connect
from .errors import ServiceError
from .library import Library, default_title
from .scope import ScopeStore

CONTRACT_VERSION = "1.0.0"
STAGES = ("planning", "synthesis", "timing", "rendering", "validation")
CONTRACT_STAGE = {"timing": "synthesis"}
# CA-707: the share of the progress bar each stage covers, as (start, end).
STAGE_SPAN = {
    "planning": (0.0, 0.25), "synthesis": (0.25, 0.55), "timing": (0.55, 0.6),
    "rendering": (0.6, 0.95), "validation": (0.95, 1.0),
}
TERMINAL = ("completed", "failed", "canceled")
CANCEL_REASONS = ("user", "sign_out", "session_expired", "account_switch", "shutdown", "source_cache_cleared")

# Fixed, safe text per code. Worker-supplied text is never stored or returned.
SAFE_ERRORS = {
    "script_invalid": "The script could not be validated.",
    "narration_failed": "Narration could not be produced.",
    "render_failed": "The video could not be rendered.",
    "output_invalid": "The generated files did not pass validation.",
    "publish_failed": "The video could not be published.",
    "worker_failed": "Generation failed.",
    "worker_unavailable": "No generation worker is available.",
    "job_interrupted": "The job was interrupted. Start a new attempt.",
    "service_shutdown": "The service stopped before the job finished. Start a new attempt.",
}

_SCHEMA_DIR = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "schemas" / "v1"
_OUTPUT_VALIDATOR: Draft202012Validator | None = None


def _output_validator() -> Draft202012Validator:
    global _OUTPUT_VALIDATOR
    if _OUTPUT_VALIDATOR is None:
        schema = json.loads((_SCHEMA_DIR / "worker-output.schema.json").read_text(encoding="utf-8"))
        _OUTPUT_VALIDATOR = Draft202012Validator(schema)
    return _OUTPUT_VALIDATOR


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---- worker interface -------------------------------------------------------


class WorkerError(Exception):
    """Raised by a worker to fail the job. Only `code` is kept, and only if it is known."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class WorkerCancelled(Exception):
    """Raised by a worker that noticed the cancellation signal."""


class JobAborted(Exception):
    """Raised inside progress() when the job no longer belongs to this runner."""


@dataclass
class WorkerContext:
    job_id: str
    snapshot: dict          # approved-evidence body, frozen at job creation
    origin_links: dict      # document_id -> origin link
    workspace: Path         # isolated, private, removed after the run
    cancel: threading.Event  # set on cancel, invalidation or shutdown
    progress: Callable[[str], None]  # progress(stage) with a name from STAGES
    # CA-707: fraction (0-1) of the current stage done; optional for workers.
    fraction: Callable[[float], None] = lambda _done: None


class Worker(Protocol):
    def run(self, ctx: WorkerContext) -> dict:
        """Return a worker-output manifest whose paths are relative to ctx.workspace."""


class UnconfiguredWorker:
    """Default until the real CA-304/CA-404 worker is wired in."""

    def run(self, ctx: WorkerContext) -> dict:
        raise WorkerError("worker_unavailable")


# ---- database helpers -------------------------------------------------------


@contextmanager
def immediate(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


class _Rejected(Exception):
    pass


@dataclass
class _Claimed:
    job_id: str
    account_id: str
    course_id: str
    token: str
    snapshot: dict
    origin_links: dict
    snapshot_id: str
    stage_index: int = 0
    progress: float = 0.0
    cancel: threading.Event = field(default_factory=threading.Event)


_STATUS_COLS = "job_id, state, stage, attempt, updated_at, error_code, error_message, progress"


def _status(row) -> dict:
    job_id, state, stage, attempt, updated_at, code, message, progress = row
    body = {
        "contract_version": CONTRACT_VERSION, "job_id": job_id, "state": state,
        "stage": stage if state in ("queued", "running", "failed") else None,
        "attempt": attempt, "updated_at": updated_at,
    }
    if state == "completed":
        body["progress"] = 1.0
    elif state == "queued":
        body["progress"] = 0.0
    elif state == "running":
        body["progress"] = round(min(1.0, max(0.0, progress or 0.0)), 4)
    if state == "failed":
        body["error"] = {"code": code or "worker_failed", "message": message or SAFE_ERRORS["worker_failed"]}
    return body


def _job_not_found() -> ServiceError:
    return ServiceError(404, "job_not_found", "Job not found.")


class JobManager:
    def __init__(self, config: AppConfig, scopes: ScopeStore, worker: Worker | None = None,
                 concurrency: int | None = None) -> None:
        self.config = config
        self.scopes = scopes
        self.worker = worker or UnconfiguredWorker()
        self.concurrency = concurrency or config.job_concurrency
        self.paths = media.MediaPaths(config)
        self.library = Library(config)
        self._running: dict[str, _Claimed] = {}
        self._lock = threading.Lock()
        self._cv = threading.Condition()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._hook: Callable[[str], None] = lambda point: None  # test seam for crash points
        self.paths.ensure()

    def _open(self):
        conn = connect(self.config.db_path)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # ---- creation, status, cancel, retry -----------------------------------

    def _insert_job(self, conn, account_id: str, preview_id: str, resolved: dict,
                    parent_id: str | None = None, attempt: int = 1) -> str:
        evidence = resolved["approved_evidence"]
        snapshot_id, job_id, now = str(uuid.uuid4()), str(uuid.uuid4()), _now()
        with immediate(conn):
            conn.execute(
                "INSERT INTO evidence_snapshots (snapshot_id, account_id, course_id, preview_id, "
                "approved_evidence_json, origin_links_json, created_at) VALUES (?,?,?,?,?,?,?)",
                (snapshot_id, account_id, evidence["course_id"], preview_id, json.dumps(evidence),
                 json.dumps(resolved["origin_links"]), now),
            )
            conn.execute(
                "INSERT INTO jobs (job_id, account_id, course_id, preview_id, snapshot_id, state, "
                "attempt, parent_job_id, created_at, updated_at) VALUES (?,?,?,?,?,'queued',?,?,?,?)",
                (job_id, account_id, evidence["course_id"], preview_id, snapshot_id, attempt, parent_id, now, now),
            )
        return job_id

    def create_job(self, account_id: str, preview_id: str, course_id: str | None = None) -> dict:
        resolved = previews.resolve_preview(self.config, account_id, preview_id)
        if course_id is not None and resolved["approved_evidence"]["course_id"] != course_id:
            raise ServiceError(404, "preview_not_found", "Source preview not found.")
        conn = self._open()
        try:
            job_id = self._insert_job(conn, account_id, preview_id, resolved)
        finally:
            conn.close()
        self.wake()
        return self.get_status(account_id, job_id)

    def get_status(self, account_id: str, job_id: str) -> dict:
        conn = self._open()
        try:
            row = conn.execute(
                f"SELECT {_STATUS_COLS} FROM jobs WHERE job_id = ? AND account_id = ?", (job_id, account_id)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise _job_not_found()
        return _status(row)

    def cancel(self, account_id: str, job_id: str) -> dict:
        conn = self._open()
        try:
            with immediate(conn):
                row = conn.execute(
                    "SELECT state FROM jobs WHERE job_id = ? AND account_id = ?", (job_id, account_id)
                ).fetchone()
                if row is None:
                    raise _job_not_found()
                if row[0] in ("completed", "failed"):
                    raise ServiceError(409, "job_not_cancelable", "The job already finished.")
                if row[0] != "canceled":
                    now = _now()
                    conn.execute(
                        "UPDATE jobs SET state = 'canceled', cancel_reason = 'user', claim_token = NULL, "
                        "finished_at = ?, updated_at = ? WHERE job_id = ? AND state IN ('queued', 'running')",
                        (now, now, job_id),
                    )
        finally:
            conn.close()
        self._signal([job_id])
        return self.get_status(account_id, job_id)

    def retry(self, account_id: str, job_id: str) -> dict:
        conn = self._open()
        try:
            row = conn.execute(
                "SELECT state, preview_id, attempt FROM jobs WHERE job_id = ? AND account_id = ?",
                (job_id, account_id),
            ).fetchone()
            if row is None:
                raise _job_not_found()
            if row[0] not in TERMINAL:
                raise ServiceError(409, "job_not_retryable", "The job has not finished.")
            # The original evidence is reused only if its preview still resolves.
            resolved = previews.resolve_preview(self.config, account_id, row[1])
            new_id = self._insert_job(conn, account_id, row[1], resolved, parent_id=job_id, attempt=row[2] + 1)
        finally:
            conn.close()
        self.wake()
        return self.get_status(account_id, new_id)

    def invalidate_account(self, account_id: str, reason: str) -> int:
        """Cancel every unfinished job of an account. Late results can no longer publish."""
        reason = reason if reason in CANCEL_REASONS else "session_expired"
        conn = self._open()
        try:
            with immediate(conn):
                ids = [r[0] for r in conn.execute(
                    "SELECT job_id FROM jobs WHERE account_id = ? AND state IN ('queued', 'running')",
                    (account_id,))]
                now = _now()
                conn.execute(
                    "UPDATE jobs SET state = 'canceled', cancel_reason = ?, claim_token = NULL, "
                    "finished_at = ?, updated_at = ? WHERE account_id = ? AND state IN ('queued', 'running')",
                    (reason, now, now, account_id),
                )
        finally:
            conn.close()
        self._signal(ids)
        return len(ids)

    def _signal(self, job_ids: list[str]) -> None:
        with self._lock:
            for job_id in job_ids:
                claimed = self._running.get(job_id)
                if claimed is not None:
                    claimed.cancel.set()

    # ---- claiming and running ----------------------------------------------

    def claim(self) -> _Claimed | None:
        """Give the oldest queued job of an active account to exactly one caller."""
        accounts = self.scopes.active_accounts()
        if not accounts:
            return None
        token, now = secrets.token_hex(16), _now()
        marks = ",".join("?" * len(accounts))
        conn = self._open()
        try:
            with immediate(conn):
                cur = conn.execute(
                    "UPDATE jobs SET state = 'running', claim_token = ?, stage = 'planning', "
                    "stage_detail = 'planning', started_at = ?, updated_at = ? "
                    f"WHERE state = 'queued' AND job_id = (SELECT job_id FROM jobs WHERE state = 'queued' "
                    f"AND account_id IN ({marks}) ORDER BY created_at, rowid LIMIT 1)",
                    (token, now, now, *accounts),
                )
                if cur.rowcount != 1:
                    return None
                row = conn.execute(
                    "SELECT j.job_id, j.account_id, j.course_id, j.snapshot_id, s.approved_evidence_json, "
                    "s.origin_links_json FROM jobs j JOIN evidence_snapshots s ON s.snapshot_id = j.snapshot_id "
                    "WHERE j.claim_token = ?", (token,),
                ).fetchone()
                conn.execute(
                    "INSERT INTO job_stage_log (job_id, stage_detail, at) VALUES (?, 'planning', ?)",
                    (row[0], now),
                )
        finally:
            conn.close()
        return _Claimed(job_id=row[0], account_id=row[1], course_id=row[2], token=token,
                        snapshot_id=row[3], snapshot=json.loads(row[4]), origin_links=json.loads(row[5]))

    def _advance(self, job: _Claimed, stage: str) -> None:
        if stage not in STAGES:
            raise WorkerError("worker_failed")
        index = STAGES.index(stage)
        if job.cancel.is_set():
            raise JobAborted()
        if index < job.stage_index:
            raise WorkerError("worker_failed")
        if index == job.stage_index and stage != "planning":
            return
        conn = self._open()
        try:
            with immediate(conn):
                now = _now()
                start = max(job.progress, STAGE_SPAN[stage][0])
                cur = conn.execute(
                    "UPDATE jobs SET stage = ?, stage_detail = ?, progress = ?, updated_at = ? "
                    "WHERE job_id = ? AND claim_token = ? AND state = 'running'",
                    (CONTRACT_STAGE.get(stage, stage), stage, start, now, job.job_id, job.token),
                )
                if cur.rowcount != 1:
                    raise JobAborted()
                if index > job.stage_index:
                    conn.execute(
                        "INSERT INTO job_stage_log (job_id, stage_detail, at) VALUES (?,?,?)",
                        (job.job_id, stage, now),
                    )
        finally:
            conn.close()
        job.stage_index = index
        job.progress = max(job.progress, STAGE_SPAN[stage][0])

    def _report(self, job: _Claimed, done: float) -> None:
        """Record progress within the current stage. Never moves backwards; writes at most every 1%."""
        if job.cancel.is_set() or not isinstance(done, (int, float)) or done != done:
            return
        start, end = STAGE_SPAN[STAGES[job.stage_index]]
        overall = start + (end - start) * min(1.0, max(0.0, float(done)))
        if overall < job.progress + 0.01:
            return
        conn = self._open()
        try:
            with immediate(conn):
                conn.execute(
                    "UPDATE jobs SET progress = ?, updated_at = ? WHERE job_id = ? AND claim_token = ? "
                    "AND state = 'running'", (overall, _now(), job.job_id, job.token),
                )
        finally:
            conn.close()
        job.progress = overall

    def _fail(self, job: _Claimed, code: str) -> None:
        code = code if code in SAFE_ERRORS else "worker_failed"
        now = _now()
        conn = self._open()
        try:
            conn.execute(
                "UPDATE jobs SET state = 'failed', error_code = ?, error_message = ?, claim_token = NULL, "
                "finished_at = ?, updated_at = ? WHERE job_id = ? AND claim_token = ? AND state = 'running'",
                (code, SAFE_ERRORS[code], now, now, job.job_id, job.token),
            )
        finally:
            conn.close()

    def run_one(self) -> bool:
        """Claim and run one job in the calling thread. False when nothing was claimable."""
        job = self.claim()
        if job is None:
            return False
        workspace = self.paths.work / job.job_id
        with self._lock:
            self._running[job.job_id] = job
        try:
            media.remove_tree(workspace)
            workspace.mkdir(mode=0o700, parents=True)
            ctx = WorkerContext(
                job_id=job.job_id, snapshot=job.snapshot, origin_links=job.origin_links,
                workspace=workspace, cancel=job.cancel, progress=lambda stage: self._advance(job, stage),
                fraction=lambda done: self._report(job, done),
            )
            try:
                manifest = self.worker.run(ctx)
            except (JobAborted, WorkerCancelled):
                if not job.cancel.is_set():
                    self._fail(job, "worker_failed")
            except WorkerError as exc:
                self._fail(job, exc.code)
            except Exception:  # noqa: BLE001 - never echo worker exception text
                self._fail(job, "worker_failed")
            else:
                self._publish(job, manifest, workspace)
        finally:
            with self._lock:
                self._running.pop(job.job_id, None)
            media.remove_tree(workspace)
            with self._cv:
                self._cv.notify_all()
        return True

    # ---- publication --------------------------------------------------------

    def _collect(self, job: _Claimed, manifest: object, workspace: Path) -> dict[str, Path]:
        if not isinstance(manifest, dict) or any(_output_validator().iter_errors(manifest)):
            raise _Rejected()
        if manifest["job_id"] != job.job_id:
            raise _Rejected()
        root = workspace.resolve()
        files: dict[str, Path] = {}
        for kind in ("video", "captions", "source_metadata"):
            path = (root / manifest["artifacts"][kind]["path"]).resolve()
            try:
                path.relative_to(root)
            except ValueError:
                raise _Rejected() from None
            if not path.is_file() or path.stat().st_size == 0:
                raise _Rejected()
            files[kind] = path
        return files

    def _publish(self, job: _Claimed, manifest: object, workspace: Path) -> None:
        if job.cancel.is_set():
            return  # state was already moved to a terminal value by whoever signaled
        try:
            self._advance(job, "validation")
        except JobAborted:
            return
        except WorkerError:
            pass
        try:
            files = self._collect(job, manifest, workspace)
        except _Rejected:
            self._fail(job, "output_invalid")
            return
        video_id = str(uuid.uuid4())
        staged = self.paths.staging / video_id
        final = self.paths.videos / video_id
        try:
            staged.mkdir(mode=0o700, parents=True)
            names = {"video": "video.mp4", "captions": "captions" + files["captions"].suffix,
                     "source_metadata": "source.json"}
            for kind, source in files.items():
                shutil.copyfile(source, staged / names[kind])
            self._hook("after_stage")
            staged.rename(final)
            self._hook("after_move")
            self._commit(job, manifest, video_id, names)
            self._export(job, video_id, final)
        except _Rejected:
            media.remove_tree(final)
            media.remove_tree(staged)
        except OSError:
            media.remove_tree(final)
            media.remove_tree(staged)
            self._fail(job, "publish_failed")

    def _export(self, job: _Claimed, video_id: str, final: Path) -> None:
        """Copy a published lesson to config.lessons_dir, if set. Best effort: never fails the job."""
        root = self.config.lessons_dir
        if root is None:
            return
        question = str(job.snapshot.get("question", ""))
        slug = re.sub(r"[^a-z0-9]+", "-", question.lower()).strip("-")[:48].strip("-") or "lesson"
        folder = Path(root) / f"{_now()[:16].replace(':', '').replace('T', '-')}-{slug}-{video_id[:8]}"
        try:
            folder.mkdir(parents=True, exist_ok=False)
            for child in final.iterdir():
                if child.is_file():
                    shutil.copyfile(child, folder / child.name)
            (folder / "lesson.json").write_text(json.dumps(
                {"video_id": video_id, "job_id": job.job_id, "course_id": job.course_id, "question": question},
                indent=2), encoding="utf-8")
        except OSError:
            print(f"[jobs] could not copy lesson {video_id} to the lessons folder", file=sys.stderr, flush=True)

    def _commit(self, job: _Claimed, manifest: dict, video_id: str, names: dict) -> None:
        """One transaction: recheck scope, state and ownership, then video row plus terminal state."""
        sources, seen = [], set()
        for excerpt in job.snapshot["excerpts"]:
            key = (excerpt["document_id"], excerpt["source_revision"], excerpt["page"])
            if key not in seen:
                seen.add(key)
                sources.append({
                    "document_id": key[0], "source_revision": key[1], "page": key[2],
                    "origin_link": job.origin_links.get(key[0]),
                })
        base = f"videos/{video_id}/"
        now = _now()
        conn = self._open()
        try:
            try:
                with self.scopes.lock, immediate(conn):
                    if not self.scopes.is_active(job.account_id):
                        raise _Rejected()
                    row = conn.execute(
                        "SELECT state, claim_token, account_id FROM jobs WHERE job_id = ?", (job.job_id,)
                    ).fetchone()
                    if row != ("running", job.token, job.account_id):
                        raise _Rejected()
                    conn.execute(
                        "INSERT INTO videos (video_id, account_id, course_id, job_id, snapshot_id, "
                        "duration_seconds, video_path, captions_path, source_path, sources_json, created_at, "
                        "question, title) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (video_id, job.account_id, job.course_id, job.job_id, job.snapshot_id,
                         manifest["duration_seconds"], base + names["video"], base + names["captions"],
                         base + names["source_metadata"], json.dumps(sources), now,
                         str(job.snapshot.get("question", "")), default_title(job.snapshot.get("question"))),
                    )
                    conn.execute(
                        "UPDATE jobs SET state = 'completed', stage = NULL, stage_detail = NULL, "
                        "claim_token = NULL, finished_at = ?, updated_at = ? WHERE job_id = ?",
                        (now, now, job.job_id),
                    )
            except _Rejected:
                if not self.scopes.is_active(job.account_id):
                    conn.execute(
                        "UPDATE jobs SET state = 'canceled', cancel_reason = 'session_expired', "
                        "claim_token = NULL, finished_at = ?, updated_at = ? "
                        "WHERE job_id = ? AND claim_token = ? AND state = 'running'",
                        (now, now, job.job_id, job.token),
                    )
                raise
        finally:
            conn.close()

    # ---- loop, shutdown, waiting -------------------------------------------

    def wake(self) -> None:
        self._wake.set()

    def start(self) -> None:
        self._stop.clear()
        for index in range(self.concurrency):
            thread = threading.Thread(target=self._loop, name=f"cuny-job-{index}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                ran = self.run_one()
            except Exception:  # noqa: BLE001 - keep the loop alive, log nothing sensitive
                ran = False
            if not ran:
                self._wake.wait(self.config.job_poll_seconds)
                self._wake.clear()

    def shutdown(self, timeout: float = 10.0) -> None:
        """Running jobs end as failed/service_shutdown. Queued jobs stay queued for the next start."""
        self._stop.set()
        self._wake.set()
        with self._lock:
            running = list(self._running.values())
        for job in running:
            self._fail(job, "service_shutdown")
            job.cancel.set()
        for thread in self._threads:
            thread.join(timeout)
        self._threads.clear()

    def wait_terminal(self, account_id: str, job_id: str, timeout: float = 10.0) -> dict:
        """Block until the job is terminal (used by tests and the shutdown path)."""
        deadline = threading.Event()
        timer = threading.Timer(timeout, deadline.set)
        timer.start()
        try:
            with self._cv:
                while True:
                    status = self.get_status(account_id, job_id)
                    if status["state"] in TERMINAL or deadline.is_set():
                        return status
                    self._cv.wait(0.05)
        finally:
            timer.cancel()


# ---- startup reconciliation ---------------------------------------------------


def reconcile(config: AppConfig, library: Library | None = None) -> dict:
    """Startup policy, run before workers start. Returns counts only.

    1. Jobs left 'running' by a dead process fail with job_interrupted. The
       stage they reached is kept. Their claim token is cleared, so a late
       result can never publish.
    2. media/work and media/staging are emptied: nothing can be running yet.
    3. Video directories without a database row are removed (interrupted
       after the move, before the commit).
    4. Video rows whose files are missing are removed with any leftovers.
    5. Rows left 'deleting' have their deletion finished.
    Queued jobs are untouched and run once their account scope is active.
    """
    paths = media.MediaPaths(config)
    paths.ensure()
    library = library or Library(config)
    now = _now()
    conn = connect(config.db_path)
    try:
        cur = conn.execute(
            "UPDATE jobs SET state = 'failed', error_code = 'job_interrupted', error_message = ?, "
            "claim_token = NULL, finished_at = ?, updated_at = ? WHERE state = 'running'",
            (SAFE_ERRORS["job_interrupted"], now, now),
        )
        interrupted = cur.rowcount
    finally:
        conn.close()
    cleared = media.clear_children(paths.work) + media.clear_children(paths.staging)
    summary = library.reconcile()
    summary.update(jobs_interrupted=interrupted, transient_dirs_removed=cleared)
    return summary
