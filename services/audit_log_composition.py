"""Select the persistent audit store for the current runtime."""

from __future__ import annotations

import os

from application.audit_log import AuditLogApplication
from services.sqlite_audit_log import SQLiteAuditLogRepository


def build_audit_log_application(environment: str, local_database_path: str) -> AuditLogApplication:
    if environment == "local":
        return AuditLogApplication(SQLiteAuditLogRepository(local_database_path))
    database_url = os.getenv("DVS_AZURE_SQL_DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("Hosted audit logging requires DVS_AZURE_SQL_DATABASE_URL.")
    from sqlalchemy import create_engine

    from services.azure_sql_audit_log import AzureSqlAuditLogRepository

    engine = create_engine(database_url, pool_pre_ping=True, pool_recycle=1800)
    return AuditLogApplication(AzureSqlAuditLogRepository(engine))
