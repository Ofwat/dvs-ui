"""Azure SQL adapter for the audit-log repository."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from application.audit_log import AuditEvent, AuditLogPage, RETENTION_DAYS


class AzureSqlAuditLogRepository:
    def __init__(self, engine):
        self._engine = engine
        with self._engine.begin() as connection:
            connection.exec_driver_sql("""
                IF OBJECT_ID(N'dbo.audit_events', N'U') IS NULL
                BEGIN
                    CREATE TABLE dbo.audit_events (
                        event_id NVARCHAR(36) NOT NULL PRIMARY KEY,
                        occurred_at NVARCHAR(32) NOT NULL,
                        event_type NVARCHAR(80) NOT NULL,
                        actor_id NVARCHAR(256) NOT NULL,
                        actor_email NVARCHAR(320) NOT NULL,
                        session_id NVARCHAR(64) NOT NULL,
                        page_path NVARCHAR(240) NOT NULL,
                        target_id NVARCHAR(128) NOT NULL,
                        target_type NVARCHAR(80) NOT NULL,
                        target_label NVARCHAR(160) NOT NULL DEFAULT '',
                        input_value NVARCHAR(500) NOT NULL DEFAULT '',
                        error_message NVARCHAR(500) NOT NULL DEFAULT '',
                        filename NVARCHAR(255) NOT NULL,
                        file_size_bytes BIGINT NULL,
                        file_sha256 NVARCHAR(64) NOT NULL,
                        status NVARCHAR(80) NOT NULL,
                        checks_selected_json NVARCHAR(MAX) NOT NULL DEFAULT '[]',
                        error_counts_json NVARCHAR(MAX) NOT NULL,
                        correlation_id NVARCHAR(128) NOT NULL,
                        user_agent NVARCHAR(256) NOT NULL,
                        application_version NVARCHAR(80) NOT NULL DEFAULT ''
                    );
                END
            """)
            connection.exec_driver_sql("""
                IF COL_LENGTH('dbo.audit_events', 'checks_selected_json') IS NULL
                    ALTER TABLE dbo.audit_events ADD checks_selected_json NVARCHAR(MAX) NOT NULL CONSTRAINT df_audit_checks DEFAULT '[]';
                IF COL_LENGTH('dbo.audit_events', 'application_version') IS NULL
                    ALTER TABLE dbo.audit_events ADD application_version NVARCHAR(80) NOT NULL CONSTRAINT df_audit_app_version DEFAULT '';
                IF COL_LENGTH('dbo.audit_events', 'target_label') IS NULL
                    ALTER TABLE dbo.audit_events ADD target_label NVARCHAR(160) NOT NULL CONSTRAINT df_audit_target_label DEFAULT '';
                IF COL_LENGTH('dbo.audit_events', 'input_value') IS NULL
                    ALTER TABLE dbo.audit_events ADD input_value NVARCHAR(500) NOT NULL CONSTRAINT df_audit_input_value DEFAULT '';
                IF COL_LENGTH('dbo.audit_events', 'error_message') IS NULL
                    ALTER TABLE dbo.audit_events ADD error_message NVARCHAR(500) NOT NULL CONSTRAINT df_audit_error_message DEFAULT '';
                IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='ix_audit_events_time' AND object_id=OBJECT_ID('dbo.audit_events'))
                    CREATE INDEX ix_audit_events_time ON dbo.audit_events(occurred_at DESC, event_id DESC);
            """)
            self._prune(connection)

    @staticmethod
    def _cutoff() -> str:
        return (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%d %H:%M:%S.%f")

    def _prune(self, connection) -> None:
        connection.execute(text("DELETE FROM dbo.audit_events WHERE occurred_at < :cutoff"), {"cutoff": self._cutoff()})

    def append(self, event: AuditEvent) -> None:
        with self._engine.begin() as connection:
            self._prune(connection)
            connection.execute(text("""
                IF NOT EXISTS (SELECT 1 FROM dbo.audit_events WHERE event_id=:event_id)
                INSERT INTO dbo.audit_events (
                    event_id, occurred_at, event_type, actor_id, actor_email, session_id,
                    page_path, target_id, target_type, target_label, input_value, error_message, filename, file_size_bytes,
                    file_sha256, status, checks_selected_json, error_counts_json, correlation_id, user_agent,
                    application_version
                ) VALUES (
                    :event_id, :occurred_at, :event_type, :actor_id, :actor_email, :session_id,
                    :page_path, :target_id, :target_type, :target_label, :input_value, :error_message, :filename, :file_size_bytes,
                    :file_sha256, :status, :checks_selected_json, :error_counts_json, :correlation_id, :user_agent,
                    :application_version
                )
            """), {
                "event_id": event.event_id, "occurred_at": event.occurred_at,
                "event_type": event.event_type, "actor_id": event.actor_id,
                "actor_email": event.actor_email, "session_id": event.session_id,
                "page_path": event.page_path, "target_id": event.target_id,
                "target_type": event.target_type, "target_label": event.target_label,
                "input_value": event.input_value, "error_message": event.error_message,
                "filename": event.filename,
                "file_size_bytes": event.file_size_bytes, "file_sha256": event.file_sha256,
                "status": event.status,
                "checks_selected_json": json.dumps(event.checks_selected, separators=(",", ":")),
                "error_counts_json": json.dumps(dict(event.error_counts), separators=(",", ":")),
                "correlation_id": event.correlation_id, "user_agent": event.user_agent,
                "application_version": event.application_version,
            })

    @staticmethod
    def _event(row) -> AuditEvent:
        try:
            counts = json.loads(row["error_counts_json"])
        except (TypeError, ValueError):
            counts = {}
        return AuditEvent(
            event_id=row["event_id"], occurred_at=row["occurred_at"], event_type=row["event_type"],
            actor_id=row["actor_id"], actor_email=row["actor_email"], session_id=row["session_id"],
            page_path=row["page_path"], target_id=row["target_id"], target_type=row["target_type"],
            target_label=row["target_label"], input_value=row["input_value"], error_message=row["error_message"],
            filename=row["filename"], file_size_bytes=row["file_size_bytes"],
            file_sha256=row["file_sha256"], status=row["status"], error_counts=counts,
            checks_selected=tuple(json.loads(row["checks_selected_json"] or "[]")),
            correlation_id=row["correlation_id"], user_agent=row["user_agent"],
            application_version=row["application_version"],
        )

    def list_page(
        self,
        page: int,
        page_size: int,
        start_at: str | None = None,
        end_at: str | None = None,
    ) -> AuditLogPage:
        with self._engine.begin() as connection:
            self._prune(connection)
            clauses = []
            parameters = {}
            if start_at is not None:
                clauses.append("occurred_at >= :start_at")
                parameters["start_at"] = start_at
            if end_at is not None:
                clauses.append("occurred_at <= :end_at")
                parameters["end_at"] = end_at
            where = " WHERE " + " AND ".join(clauses) if clauses else ""
            total = int(connection.execute(text("SELECT COUNT(*) FROM dbo.audit_events" + where), parameters).scalar_one())
            page_count = max(1, (total + page_size - 1) // page_size)
            page = min(page, page_count)
            rows = connection.execute(text("""
                SELECT * FROM dbo.audit_events
                """ + where + """
                ORDER BY occurred_at DESC, event_id DESC
                OFFSET :offset ROWS FETCH NEXT :limit ROWS ONLY
            """), {**parameters, "offset": (page - 1) * page_size, "limit": page_size}).mappings().all()
            return AuditLogPage(tuple(self._event(row) for row in rows), page, page_size, total)

    def iter_range(self, start_at: str, end_at: str, batch_size: int = 500):
        last_time = None
        last_id = None
        while True:
            cursor_clause = ""
            parameters = {"start_at": start_at, "end_at": end_at, "limit": batch_size}
            if last_time is not None:
                cursor_clause = " AND (occurred_at < :last_time OR (occurred_at = :last_time AND event_id < :last_id))"
                parameters.update({"last_time": last_time, "last_id": last_id})
            with self._engine.begin() as connection:
                self._prune(connection)
                rows = connection.execute(text("""
                    SELECT * FROM dbo.audit_events
                    WHERE occurred_at >= :start_at AND occurred_at <= :end_at
                """ + cursor_clause + """
                    ORDER BY occurred_at DESC, event_id DESC
                    OFFSET 0 ROWS FETCH NEXT :limit ROWS ONLY
                """), parameters).mappings().all()
            events = tuple(self._event(row) for row in rows)
            if not events:
                return
            yield from events
            last_time = events[-1].occurred_at
            last_id = events[-1].event_id

    def shutdown(self) -> None:
        self._engine.dispose()
