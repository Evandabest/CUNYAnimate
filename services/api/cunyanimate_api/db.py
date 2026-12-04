"""SQLite migration runner. Safe for repeated and concurrent starts."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
_NAME_RE = re.compile(r"^(\d+)_.*\.sql$")


def _split_statements(sql: str) -> list[str]:
    """Split a script into statements without executescript (it auto-commits)."""
    statements: list[str] = []
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                statements.append(buf.strip())
            buf = ""
    if buf.strip():
        statements.append(buf.strip())
    return statements


def _pending_files() -> list[tuple[int, Path]]:
    found = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        match = _NAME_RE.match(path.name)
        if match:
            found.append((int(match.group(1)), path))
    return sorted(found)


def connect(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(str(db_path), timeout=30, isolation_level=None)


def run_migrations(db_path: Path) -> int:
    """Apply pending migrations in one transaction. Returns the applied version."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at TEXT)"
            )
            # Read applied versions INSIDE the write transaction.
            applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
            for version, path in _pending_files():
                if version in applied:
                    continue
                for statement in _split_statements(path.read_text(encoding="utf-8")):
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (version, datetime.now(timezone.utc).isoformat()),
                )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        return current_version(conn)
    finally:
        conn.close()


def current_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
    return int(row[0])


def read_schema_version(db_path: Path) -> int:
    conn = connect(db_path)
    try:
        return current_version(conn)
    finally:
        conn.close()
