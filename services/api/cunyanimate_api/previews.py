"""Evidence retrieval, source previews and the preview resolver (CA-303).

Retrieval ranks FTS5 matches inside one account, course and optional document,
using each document's active revision only. A preview stores exact evidence
references (not excerpt text) under a random opaque ID. The resolver is the
service boundary for CA-403: it returns approved-evidence for the exact
passages displayed, or a refresh-required error.

Nothing here logs questions or excerpts.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from .config import AppConfig
from .db import connect
from .errors import ServiceError

CONTRACT_VERSION = "1.0.0"
MAX_QUESTION_CHARS = 20_000  # a runaway-paste guard, not a writing limit (CA-701)
MAX_ID_CHARS = 200
MAX_QUERY_TERMS = 12
MAX_TERM_CHARS = 40
_TERM_RE = re.compile(r"[^\W_]+", re.UNICODE)
# Dropped so question filler does not match every passage. Operators such as
# AND, OR, NOT and NEAR are NOT special here: every term is quoted.
_STOPWORDS = frozenset(
    "a an the of to in on at is are was were be do does did how what why when which who "
    "and or not near with for by as it its this that these those from into can".split()
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat()


def _open(config: AppConfig):
    conn = connect(config.db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def build_fts_query(question: str) -> str | None:
    """Turn free text into a safe FTS5 query: quoted terms joined by OR.

    Every term is a double-quoted string of letters and digits, so quotes,
    '*', '-', ':', parentheses and the words NEAR, AND, OR, NOT are plain text.
    Returns None when no searchable term remains.
    """
    seen: list[str] = []
    for raw in _TERM_RE.findall(question.lower()):
        term = raw[:MAX_TERM_CHARS]
        if term in _STOPWORDS or term in seen:
            continue
        seen.append(term)
        if len(seen) == MAX_QUERY_TERMS:
            break
    if not seen:
        return None
    return " OR ".join(f'"{term}"' for term in seen)


def clip_excerpt(text: str, limit: int) -> str:
    """Trim to at most `limit` characters on a word boundary. Deterministic."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    head, sep, _ = cut.rpartition(" ")
    return (head if sep and head else cut).rstrip()


def _validate_id(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_ID_CHARS:
        raise ServiceError(400, "invalid_request", f"'{label}' must be a non-empty string.")
    return value


def validate_request(body: object) -> dict:
    if not isinstance(body, dict):
        raise ServiceError(400, "invalid_request", "Preview request must be a JSON object.")
    unknown = set(body) - {"contract_version", "course_id", "question", "document_id"}
    if unknown:
        raise ServiceError(400, "invalid_request", "Preview request has unsupported fields.")
    if body.get("contract_version") != CONTRACT_VERSION:
        raise ServiceError(400, "invalid_request", "Unsupported contract_version.")
    course_id = _validate_id(body.get("course_id"), "course_id")
    question = body.get("question")
    if not isinstance(question, str) or not question.strip():
        raise ServiceError(400, "invalid_request", "'question' must be a non-empty string.")
    question = " ".join(question.split())
    if len(question) > MAX_QUESTION_CHARS:
        raise ServiceError(400, "invalid_request", "'question' is too long.")
    if build_fts_query(question) is None:
        raise ServiceError(400, "invalid_request", "'question' has no searchable words.")
    document_id = body.get("document_id")
    if document_id is not None:
        document_id = _validate_id(document_id, "document_id")
    return {"course_id": course_id, "question": question, "document_id": document_id}


def retrieve(config: AppConfig, account_id: str, course_id: str, question: str,
             document_id: str | None = None) -> list[dict]:
    """Rank matches and include the top match's continuation when space allows."""
    query = build_fts_query(question)
    if query is None:
        return []
    sql = (
        "SELECT d.document_id, r.source_revision, c.page, c.id, c.text, d.source_link, c.revision_pk, c.chunk_index "
        "FROM chunks_fts f JOIN chunks c ON c.id = f.rowid "
        "JOIN revisions r ON r.id = c.revision_pk "
        "JOIN documents d ON d.id = r.document_pk AND d.active_revision_id = r.id "
        "WHERE chunks_fts MATCH ? AND d.account_id = ? AND d.course_id = ? "
    )
    args: list = [query, account_id, course_id]
    if document_id is not None:
        sql += "AND d.document_id = ? "
        args.append(document_id)
    sql += "ORDER BY f.rank, d.document_id, c.page, c.chunk_index LIMIT ?"
    args.append(config.preview_max_excerpts)
    conn = _open(config)
    try:
        # Read matches and their continuation from the same index snapshot.
        conn.execute("BEGIN")
        rows = conn.execute(sql, args).fetchall()
        if rows and len(rows) < config.preview_max_excerpts:
            doc, revision, page, _, _, link, revision_pk, chunk_index = rows[0]
            following = conn.execute(
                "SELECT page, id, text, chunk_index FROM chunks "
                "WHERE revision_pk = ? AND page BETWEEN ? AND ? "
                "AND (page, chunk_index) > (?, ?) ORDER BY page, chunk_index LIMIT 1",
                (revision_pk, page, page + 1, page, chunk_index),
            ).fetchone()
            if following and all(row[3] != following[1] for row in rows):
                next_page, next_id, next_text, next_index = following
                rows.insert(1, (doc, revision, next_page, next_id, next_text, link, revision_pk, next_index))
    finally:
        conn.close()
    return [
        {
            "document_id": r[0], "source_revision": r[1], "page": r[2], "chunk_id": r[3],
            "text": clip_excerpt(r[4], config.preview_excerpt_chars), "origin_link": r[5],
        }
        for r in rows
    ]


def purge_expired(config: AppConfig, now: datetime | None = None) -> int:
    """Cleanup policy: delete previews expired longer than the retention window.

    Rows stay for `preview_retention_seconds` after expiry so the resolver can
    say 'expired' rather than 'not found'. Runs on every preview creation.
    """
    cutoff = _iso((now or _now()) - timedelta(seconds=config.preview_retention_seconds))
    conn = _open(config)
    try:
        cur = conn.execute("DELETE FROM previews WHERE expires_at < ?", (cutoff,))
        return cur.rowcount
    finally:
        conn.close()


def invalidate_account(config: AppConfig, account_id: str, now: datetime | None = None) -> None:
    """Mark every preview of an account unusable (scope invalidation)."""
    conn = _open(config)
    try:
        conn.execute(
            "UPDATE previews SET invalidated_at = ? WHERE account_id = ? AND invalidated_at IS NULL",
            (_iso(now or _now()), account_id),
        )
    finally:
        conn.close()


def create_preview(config: AppConfig, account_id: str, request: dict, now: datetime | None = None) -> dict:
    """Create a preview. Returns a body valid against preview.schema.json.

    Raises 422 insufficient_evidence (nothing stored) when no passage matches.
    """
    now = now or _now()
    hits = retrieve(config, account_id, request["course_id"], request["question"], request["document_id"])
    if not hits:
        raise ServiceError(
            422, "insufficient_evidence",
            "The course material has no passages that answer this question.",
        )
    preview_id = secrets.token_urlsafe(32)
    expires_at = now + timedelta(seconds=config.preview_ttl_seconds)
    refs = [
        {"document_id": h["document_id"], "source_revision": h["source_revision"],
         "page": h["page"], "chunk_id": h["chunk_id"], "text_length": len(h["text"])}
        for h in hits
    ]
    conn = _open(config)
    try:
        conn.execute(
            "INSERT INTO previews (preview_id, account_id, course_id, document_id, question, "
            "evidence_json, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            (preview_id, account_id, request["course_id"], request["document_id"],
             request["question"], json.dumps(refs), _iso(now), _iso(expires_at)),
        )
    finally:
        conn.close()
    purge_expired(config, now)
    return {
        "contract_version": CONTRACT_VERSION,
        "preview_id": preview_id,
        "account_id": account_id,
        "course_id": request["course_id"],
        "question": request["question"],
        "expires_at": _iso(expires_at),
        "excerpts": [
            {k: h[k] for k in ("document_id", "source_revision", "page", "text")} for h in hits
        ],
    }


def _refresh(reason: str) -> ServiceError:
    return ServiceError(
        409, "preview_refresh_required",
        f"The source preview is {reason}. Create a new preview.",
    )


def resolve_preview(config: AppConfig, account_id: str, preview_id: str,
                    now: datetime | None = None) -> dict:
    """Service boundary for CA-403.

    Returns {"approved_evidence": <approved-evidence body>, "origin_links": {document_id: link}}
    holding exactly the evidence the preview displayed. Raises:
      404 preview_not_found: unknown ID or another account's preview (indistinguishable).
      409 preview_refresh_required: expired, invalidated, or any source revision changed.
    """
    now = now or _now()
    conn = _open(config)
    try:
        row = conn.execute(
            "SELECT course_id, question, evidence_json, expires_at, invalidated_at "
            "FROM previews WHERE preview_id = ? AND account_id = ?",
            (preview_id if isinstance(preview_id, str) else "", account_id),
        ).fetchone()
        if row is None:
            raise ServiceError(404, "preview_not_found", "Source preview not found.")
        course_id, question, evidence_json, expires_at, invalidated_at = row
        if invalidated_at is not None:
            raise _refresh("no longer valid")
        if datetime.fromisoformat(expires_at) <= now:
            raise _refresh("expired")
        excerpts, links = [], {}
        for ref in json.loads(evidence_json):
            if "text_length" not in ref:
                raise _refresh("from an older version")
            found = conn.execute(
                "SELECT c.text, d.source_link FROM chunks c "
                "JOIN revisions r ON r.id = c.revision_pk "
                "JOIN documents d ON d.id = r.document_pk AND d.active_revision_id = r.id "
                "WHERE c.id = ? AND c.page = ? AND r.source_revision = ? AND d.document_id = ? "
                "AND d.account_id = ? AND d.course_id = ?",
                (ref["chunk_id"], ref["page"], ref["source_revision"], ref["document_id"],
                 account_id, course_id),
            ).fetchone()
            if found is None:
                raise _refresh("out of date because the source changed")
            excerpts.append({
                "document_id": ref["document_id"], "source_revision": ref["source_revision"],
                "page": ref["page"], "text": found[0][:ref["text_length"]],
            })
            links[ref["document_id"]] = found[1]
    finally:
        conn.close()
    return {
        "approved_evidence": {
            "contract_version": CONTRACT_VERSION,
            "preview_id": preview_id,
            "account_id": account_id,
            "course_id": course_id,
            "question": question,
            "approved_at": _iso(now),
            "excerpts": excerpts,
        },
        "origin_links": links,
    }
