"""Remove cached sources and invalidate previews in one SQLite transaction."""

from __future__ import annotations

from datetime import datetime, timezone

from .db import connect


def remove_sources(config, account_id: str, course_id: str | None = None,
                   document_id: str | None = None) -> None:
    conn = connect(config.db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        if course_id is None:
            conn.execute("DELETE FROM previews WHERE account_id = ?", (account_id,))
        else:
            conn.execute(
                "UPDATE previews SET invalidated_at = ? "
                "WHERE account_id = ? AND course_id = ? AND invalidated_at IS NULL "
                "AND (? IS NULL OR document_id = ? OR EXISTS ("
                "SELECT 1 FROM json_each(previews.evidence_json) "
                "WHERE json_extract(value, '$.document_id') = ?))",
                (datetime.now(timezone.utc).isoformat(), account_id, course_id, document_id, document_id, document_id),
            )
        conn.execute(
            "DELETE FROM documents WHERE account_id = ? AND (? IS NULL OR course_id = ?) "
            "AND (? IS NULL OR document_id = ?)",
            (account_id, course_id, course_id, document_id, document_id),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
