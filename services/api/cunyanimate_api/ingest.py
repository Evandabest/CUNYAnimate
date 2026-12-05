"""PDF ingestion: bounded read, hash, extract, and atomic index replacement."""

from __future__ import annotations

import hashlib
import os
import tempfile
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from .config import AppConfig
from .db import connect
from .errors import ServiceError
from .pdf_extract import extract_pages

CONTRACT_VERSION = "1.0.0"
_READ_CHUNK = 64 * 1024
_REQUIRED = ("contract_version", "account_id", "course_id", "document_id", "title", "source_link", "source_revision")
_ALLOWED = set(_REQUIRED) | {"size_bytes", "revision_hint"}


def validate_metadata(meta: object) -> dict:
    """Validate source-metadata (hand-checked mirror of the v1 schema)."""

    def bad(msg: str) -> ServiceError:
        return ServiceError(400, "invalid_request", msg)

    if not isinstance(meta, dict):
        raise bad("Document metadata must be a JSON object.")
    unknown = set(meta) - _ALLOWED
    if unknown:
        raise bad("Document metadata has unsupported fields.")
    for key in _REQUIRED:
        value = meta.get(key)
        if not isinstance(value, str) or not value:
            raise bad(f"Document metadata field '{key}' is required.")
    if meta["contract_version"] != CONTRACT_VERSION:
        raise bad("Unsupported contract_version.")
    parsed = urlparse(meta["source_link"])
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise bad("Document metadata field 'source_link' must be an http(s) URI.")
    size = meta.get("size_bytes")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size < 0):
        raise bad("Document metadata field 'size_bytes' must be a non-negative integer.")
    if "revision_hint" in meta and not isinstance(meta["revision_hint"], str):
        raise bad("Document metadata field 'revision_hint' must be a string.")
    return meta


def tmp_dir(config: AppConfig) -> Path:
    path = config.app_data_dir / "tmp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def spool_bounded(stream, config: AppConfig, dest: Path) -> tuple[str, int]:
    """Copy stream to dest in chunks, enforcing the byte limit. Returns (sha256, size)."""
    digest = hashlib.sha256()
    total = 0
    first = True
    with open(dest, "wb") as out:
        while True:
            block = stream.read(_READ_CHUNK)
            if not block:
                break
            if first:
                first = False
                if not block.lstrip(b"\x00 \t\r\n").startswith(b"%PDF-"):
                    raise ServiceError(422, "pdf_malformed", "The file is not a readable PDF.")
            total += len(block)
            if config.max_pdf_bytes is not None and total > config.max_pdf_bytes:
                raise ServiceError(413, "pdf_too_large", "The PDF is larger than the configured size limit.")
            digest.update(block)
            out.write(block)
    if total == 0:
        raise ServiceError(422, "pdf_malformed", "The file is not a readable PDF.")
    return digest.hexdigest(), total


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fault_point(stage: str) -> None:
    """Hook for tests to inject a failure during replacement. No-op in production."""


def _open(db_path: Path):
    conn = connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _active(conn, account_id, course_id, document_id):
    return conn.execute(
        "SELECT d.id, r.id, r.source_revision, r.content_hash, r.page_count, r.chunk_count "
        "FROM documents d LEFT JOIN revisions r ON r.id = d.active_revision_id "
        "WHERE d.account_id = ? AND d.course_id = ? AND d.document_id = ?",
        (account_id, course_id, document_id),
    ).fetchone()


def list_indexed(config: AppConfig, account_id: str, course_id: str) -> list[dict]:
    """Return the account's documents in a course that have an active, searchable revision."""
    conn = _open(config.db_path)
    try:
        rows = conn.execute(
            "SELECT d.document_id, r.source_revision, r.page_count "
            "FROM documents d JOIN revisions r ON r.id = d.active_revision_id "
            "WHERE d.account_id = ? AND d.course_id = ? ORDER BY d.document_id",
            (account_id, course_id),
        ).fetchall()
    finally:
        conn.close()
    return [{"document_id": r[0], "source_revision": r[1], "page_count": r[2]} for r in rows]


def _result(meta, outcome, revision, content_hash, pages, chunks) -> dict:
    return {
        "contract_version": CONTRACT_VERSION,
        "course_id": meta["course_id"],
        "document_id": meta["document_id"],
        "source_revision": revision,
        "content_hash": content_hash,
        "outcome": outcome,
        "page_count": pages,
        "chunk_count": chunks,
    }


def ingest_pdf(config: AppConfig, meta: dict, upload_stream, publish=nullcontext) -> dict:
    """Ingest one PDF. Outcome is 'indexed', 'updated' or 'unchanged'."""
    fd, name = tempfile.mkstemp(prefix="ingest-", suffix=".pdf", dir=tmp_dir(config))
    os.close(fd)
    temp = Path(name)
    try:
        content_hash, size = spool_bounded(upload_stream, config, temp)
        acct, course, doc = meta["account_id"], meta["course_id"], meta["document_id"]

        with publish():
            conn = _open(config.db_path)
            try:
                row = _active(conn, acct, course, doc)
            finally:
                conn.close()
            if row and row[1] is not None and row[3] == content_hash:
                return _result(meta, "unchanged", row[2], row[3], row[4], row[5])

        page_count, chunks = extract_pages(temp, config.max_pdf_pages, config.chunk_chars)

        with publish():
            conn = _open(config.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    outcome = _replace(conn, meta, content_hash, size, page_count, chunks)
                    conn.execute("COMMIT")
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
            finally:
                conn.close()
        if outcome == "unchanged":  # lost a race with an identical ingest
            return _result(meta, "unchanged", meta["source_revision"], content_hash, page_count, len(chunks))
        return _result(meta, outcome, meta["source_revision"], content_hash, page_count, len(chunks))
    finally:
        temp.unlink(missing_ok=True)


def _replace(conn, meta, content_hash, size, page_count, chunks) -> str:
    acct, course, doc = meta["account_id"], meta["course_id"], meta["document_id"]
    row = _active(conn, acct, course, doc)  # re-read inside the write lock
    now = _now()
    if row is None:
        cur = conn.execute(
            "INSERT INTO documents (account_id, course_id, document_id, title, source_link, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (acct, course, doc, meta["title"], meta["source_link"], now, now),
        )
        doc_pk, old_rev, outcome = cur.lastrowid, None, "indexed"
    else:
        doc_pk, old_rev = row[0], row[1]
        if old_rev is not None and row[3] == content_hash:
            return "unchanged"
        outcome = "updated" if old_rev is not None else "indexed"
        if old_rev is not None and row[2] == meta["source_revision"]:
            raise ServiceError(
                409, "revision_conflict",
                "This source revision is already indexed with different content.",
            )
    # Remove the old revision (chunks and FTS rows go with it) and add the new one.
    if old_rev is not None:
        conn.execute("DELETE FROM chunks WHERE revision_pk = ?", (old_rev,))
        conn.execute("DELETE FROM revisions WHERE id = ?", (old_rev,))
    cur = conn.execute(
        "INSERT INTO revisions (document_pk, source_revision, content_hash, size_bytes, "
        "page_count, chunk_count, created_at) VALUES (?,?,?,?,?,?,?)",
        (doc_pk, meta["source_revision"], content_hash, size, page_count, len(chunks), now),
    )
    rev_pk = cur.lastrowid
    conn.executemany(
        "INSERT INTO chunks (revision_pk, page, chunk_index, text) VALUES (?,?,?,?)",
        [(rev_pk, page, idx, text) for page, idx, text in chunks],
    )
    _fault_point("after_chunks")
    conn.execute(
        "UPDATE documents SET active_revision_id = ?, title = ?, source_link = ?, updated_at = ? WHERE id = ?",
        (rev_pk, meta["title"], meta["source_link"], now, doc_pk),
    )
    _fault_point("after_pointer")
    return outcome


def search(db_path: Path, account_id: str, course_id: str, query: str, limit: int = 10) -> list[dict]:
    """Search the active revisions of one account's course. Used by retrieval (CA-302)."""
    conn = _open(db_path)
    try:
        rows = conn.execute(
            "SELECT d.document_id, r.source_revision, c.page, c.id, c.text "
            "FROM chunks_fts f JOIN chunks c ON c.id = f.rowid "
            "JOIN revisions r ON r.id = c.revision_pk "
            "JOIN documents d ON d.id = r.document_pk AND d.active_revision_id = r.id "
            "WHERE chunks_fts MATCH ? AND d.account_id = ? AND d.course_id = ? "
            "ORDER BY rank LIMIT ?",
            (query, account_id, course_id, limit),
        ).fetchall()
    finally:
        conn.close()
    return [
        {"document_id": r[0], "source_revision": r[1], "page": r[2], "chunk_id": r[3], "text": r[4]}
        for r in rows
    ]
