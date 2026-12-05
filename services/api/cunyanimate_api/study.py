"""CA-712: stored study notes and quizzes for a student's own lessons."""

from __future__ import annotations

from datetime import datetime, timezone
from html import unescape
import json
import sqlite3
import sys
import threading

from .config import AppConfig
from .errors import ServiceError
from .library import Library

KINDS = ("notes", "quiz")
MAX_CAPTION_CHARS = 32_000

_FAILURES = {
    "study_timeout": (504, "Writing took too long. Try again."),
    "study_throttled": (503, "The writing service is busy. Try again later."),
    "study_credentials": (503, "The writing service is not set up. Check the OpenAI settings."),
    "study_refused": (502, "The writing service declined this lesson."),
    "study_invalid": (502, "The result did not match the lesson's sources. Try again."),
    "study_failed": (502, "Could not write this. Try again."),
}


def _not_found() -> ServiceError:
    return ServiceError(404, "video_not_found", "That lesson is no longer in your library.")


class StudyMaterials:
    def __init__(self, config: AppConfig, library: Library, writer=None) -> None:
        self.config = config
        self.library = library
        self.writer = writer
        self._busy: set[tuple[str, str]] = set()
        self._lock = threading.Lock()

    def _open(self):
        conn = sqlite3.connect(self.config.db_path, isolation_level=None)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _evidence(self, conn, account_id: str, video_id: str) -> dict:
        row = conn.execute(
            "SELECT s.approved_evidence_json FROM videos v JOIN evidence_snapshots s ON s.snapshot_id = v.snapshot_id "
            "WHERE v.video_id = ? AND v.account_id = ? AND v.deletion_state = 'active'", (video_id, account_id),
        ).fetchone()
        if row is None:
            raise _not_found()
        return json.loads(row[0])

    def _narration(self, account_id: str, video_id: str) -> str:
        """Read the lesson's spoken script from its published caption cues."""
        try:
            path, _ = self.library.media_file(account_id, video_id, "captions")
            with path.open(encoding="utf-8-sig") as captions:
                content = captions.read(MAX_CAPTION_CHARS + 1)
        except (ServiceError, OSError, UnicodeError):
            return ""
        if len(content) > MAX_CAPTION_CHARS:
            content = content.rsplit("\n\n", 1)[0]

        cues = []
        for block in content.strip().split("\n\n"):
            lines = block.splitlines()
            timing = next((index for index, line in enumerate(lines[:2]) if " --> " in line), None)
            if timing is not None:
                cues.append(unescape(" ".join(lines[timing + 1:])))
        return " ".join(cues).strip()

    def get(self, account_id: str, video_id: str, kind: str) -> dict:
        if kind not in KINDS:
            raise ServiceError(404, "not_found", "Not found.")
        conn = self._open()
        try:
            self._evidence(conn, account_id, video_id)
            row = conn.execute(
                "SELECT body_json, created_at, pdf IS NOT NULL FROM study_materials WHERE video_id = ? AND kind = ?",
                (video_id, kind),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise ServiceError(404, "study_not_written", "Nothing written yet for this lesson.")
        return {"contract_version": "1.0.0", "video_id": video_id, "kind": kind,
                "created_at": row[1], "content": json.loads(row[0]), "has_pdf": bool(row[2])}

    def pdf(self, account_id: str, video_id: str) -> bytes:
        """CA-716: the notes' typeset PDF."""
        conn = self._open()
        try:
            self._evidence(conn, account_id, video_id)
            row = conn.execute(
                "SELECT pdf FROM study_materials WHERE video_id = ? AND kind = 'notes' AND pdf IS NOT NULL", (video_id,),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise ServiceError(404, "study_not_written", "These notes have no typeset PDF.")
        return bytes(row[0])

    def write(self, account_id: str, video_id: str, body: object) -> dict:
        if not isinstance(body, dict) or set(body) != {"contract_version", "kind"} \
                or body["contract_version"] != "1.0.0" or body["kind"] not in KINDS:
            raise ServiceError(400, "invalid_request", "Ask for notes or a quiz.")
        kind = body["kind"]
        if self.writer is None:
            raise ServiceError(503, "study_unavailable", "Notes and quizzes need the OpenAI settings.")
        conn = self._open()
        try:
            evidence = self._evidence(conn, account_id, video_id)
        finally:
            conn.close()
        key = (video_id, kind)
        with self._lock:
            if key in self._busy:
                raise ServiceError(409, "study_in_progress", "Already writing this. Wait a moment.")
            self._busy.add(key)
        try:
            try:
                narration = self._narration(account_id, video_id) if kind == "notes" else ""
                result = self.writer.write(kind, evidence, narration=narration)
                content, pdf = result if isinstance(result, tuple) else (result, None)
            except Exception as failure:  # the writer's StudyFailure carries a fixed code; anything else is study_failed
                code = getattr(failure, "code", None)
                code = code if code in _FAILURES else "study_failed"
                if code == "study_failed":
                    print(f"[study] {kind} failed: {type(failure).__name__}", file=sys.stderr, flush=True)
                status, message = _FAILURES[code]
                raise ServiceError(status, code, message) from None
            created = datetime.now(timezone.utc).isoformat(timespec="seconds")
            conn = self._open()
            try:
                # The lesson may have been removed while writing; the foreign key then refuses the row.
                conn.execute(
                    "INSERT INTO study_materials (video_id, kind, body_json, created_at, pdf) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT (video_id, kind) DO UPDATE SET body_json = excluded.body_json, "
                    "created_at = excluded.created_at, pdf = excluded.pdf",
                    (video_id, kind, json.dumps(content, separators=(",", ":")), created, pdf),
                )
            except sqlite3.IntegrityError:
                raise _not_found() from None
            finally:
                conn.close()
        finally:
            with self._lock:
                self._busy.discard(key)
        return {"contract_version": "1.0.0", "video_id": video_id, "kind": kind, "created_at": created,
                "content": content, "has_pdf": pdf is not None}
