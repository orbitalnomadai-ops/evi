"""Append-only audit log stored in SQLite (data/audit.db)."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from core.config import DATA_DIR

AUDIT_DB = DATA_DIR / "audit.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       TEXT NOT NULL,
    actor    TEXT NOT NULL,
    action   TEXT NOT NULL,
    params   TEXT NOT NULL,
    risk     TEXT NOT NULL,
    decision TEXT NOT NULL,
    detail   TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""


def _connect() -> sqlite3.Connection:
    AUDIT_DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(AUDIT_DB)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def record(actor: str, action: str, params: dict, risk: str,
           decision: str, detail: str) -> None:
    """Add one entry. Never put secrets (tokens, passwords) in params."""
    ts = datetime.now(timezone.utc).isoformat()
    with closing(_connect()) as con, con:
        con.execute(
            "INSERT INTO audit_log (ts, actor, action, params, risk, decision, detail) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (ts, actor, action, json.dumps(params), risk, decision, detail),
        )


def recent(limit: int = 20) -> list[dict]:
    """Newest entries first."""
    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]