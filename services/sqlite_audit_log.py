"""Persistent local SQLite adapter for the audit-log repository."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from threading import RLock

from application.audit_log import AuditEvent, AuditLogPage, RETENTION_DAYS


class SQLiteAuditLogRepository:
    def __init__(self, database_path: str | Path):
        self._path = str(database_path)
        self._lock = RLock()
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(self._path, check_same_thread=False, timeout=10)
        self._connection.row_factory = sqlite3.Row
        with self._lock, self._connection:
            self._connection.execute("PRAGMA busy_timeout = 10000")
            self._connection.execute("PRAGMA foreign_keys = ON")
            if self._path != ":memory:":
                self._connection.execute("PRAGMA journal_mode = WAL")
            self._connection.execute("""
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    occurred_at TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    actor_email TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    page_path TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    target_type TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_size_bytes INTEGER,
                    file_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    checks_selected_json TEXT NOT NULL DEFAULT '[]',
                    error_counts_json TEXT NOT NULL,
                    correlation_id TEXT NOT NULL,
                    user_agent TEXT NOT NULL
                )
            """)
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS ix_audit_events_time ON audit_events(occurred_at DESC, event_id DESC)"
            )
            columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(audit_events)")}
            if "checks_selected_json" not in columns:
                self._connection.execute("ALTER TABLE audit_events ADD COLUMN checks_selected_json TEXT NOT NULL DEFAULT '[]'")
            self._prune()

    def _prune(self) -> None:
        self._connection.execute(
            "DELETE FROM audit_events WHERE occurred_at < datetime('now', ?) ",
            (f"-{RETENTION_DAYS} days",),
        )

    @staticmethod
    def _values(event: AuditEvent) -> tuple:
        return (
            event.event_id, event.occurred_at, event.event_type, event.actor_id,
            event.actor_email, event.session_id, event.page_path, event.target_id,
            event.target_type, event.filename, event.file_size_bytes, event.file_sha256,
            event.status, json.dumps(event.checks_selected, separators=(",", ":")),
            json.dumps(dict(event.error_counts), separators=(",", ":")),
            event.correlation_id, event.user_agent,
        )

    def append(self, event: AuditEvent) -> None:
        with self._lock, self._connection:
            self._prune()
            self._connection.execute(
                """INSERT OR IGNORE INTO audit_events (
                    event_id, occurred_at, event_type, actor_id, actor_email, session_id,
                    page_path, target_id, target_type, filename, file_size_bytes,
                    file_sha256, status, checks_selected_json, error_counts_json, correlation_id, user_agent
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                self._values(event),
            )

    @staticmethod
    def _event(row: sqlite3.Row) -> AuditEvent:
        try:
            counts = json.loads(row["error_counts_json"])
        except (TypeError, ValueError):
            counts = {}
        return AuditEvent(
            event_id=row["event_id"], occurred_at=row["occurred_at"], event_type=row["event_type"],
            actor_id=row["actor_id"], actor_email=row["actor_email"], session_id=row["session_id"],
            page_path=row["page_path"], target_id=row["target_id"], target_type=row["target_type"],
            filename=row["filename"], file_size_bytes=row["file_size_bytes"],
            file_sha256=row["file_sha256"], status=row["status"], error_counts=counts,
            checks_selected=tuple(json.loads(row["checks_selected_json"] or "[]")),
            correlation_id=row["correlation_id"], user_agent=row["user_agent"],
        )

    def list_page(self, page: int, page_size: int) -> AuditLogPage:
        with self._lock, self._connection:
            self._prune()
            total = int(self._connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0])
            page_count = max(1, (total + page_size - 1) // page_size)
            page = min(page, page_count)
            rows = self._connection.execute(
                "SELECT * FROM audit_events ORDER BY occurred_at DESC, event_id DESC LIMIT ? OFFSET ?",
                (page_size, (page - 1) * page_size),
            ).fetchall()
            return AuditLogPage(tuple(self._event(row) for row in rows), page, page_size, total)
