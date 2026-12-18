"""Azure SQL/Blob/Queue adapter for durable, owner-scoped validation jobs.

This module is imported only by the hosted composition root. Local runs continue
to use ``LocalBasicValidationJobs`` and do not need Azure SDKs or Blob Storage.
"""

from __future__ import annotations

import base64
import argparse
import json
import logging
import os
from typing import Any
from uuid import uuid4

from application.basic_validation import BasicValidationJobs
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationJobError,
    BasicValidationPoll,
    BasicValidationRequest,
    BasicValidationResult,
    CHECKING_WORKBOOKS,
    RUNNING_CHECKS,
)
from services.basic_validation import validate_basic_request

_LOGGER = logging.getLogger(__name__)
_RESULT_TTL_SECONDS = 600
_MAX_ACTIVE_JOBS = 2
_MESSAGE_VERSION = 1
_SERVICE_ERROR = BasicValidationJobError(
    "service_error", "We could not complete validation. Try again. Your uploaded workbooks were removed."
)


def validation_queue_message(job_id: str) -> str:
    """Serialize the v1 worker handover; never place user or file data in Queue."""
    if not isinstance(job_id, str) or len(job_id) != 32:
        raise ValueError("A validation queue message needs an opaque job ID.")
    return json.dumps({
        "message_type": "validation.requested",
        "schema_version": _MESSAGE_VERSION,
        "message_id": job_id,
        "job_id": job_id,
    }, separators=(",", ":"))


def _decode_upload(contents: str | None) -> bytes:
    if not isinstance(contents, str) or "," not in contents:
        raise ValueError("Validated upload is missing its data URI.")
    return base64.b64decode(contents.split(",", 1)[1], validate=True)


class AzureBasicValidationJobs(BasicValidationJobs):
    """Hosted adapter. SQL is authoritative; queue messages contain opaque IDs only."""

    def __init__(self, *, engine: Any, blob_service: Any, queue_client: Any, container_name: str):
        self._engine = engine
        self._blob_service = blob_service
        self._queue = queue_client
        self._container_name = container_name
        self._container = blob_service.get_container_client(container_name)
        # Provision storage resources outside the app. Runtime identities should
        # need data access, not permission to create or reconfigure infrastructure.
        container_properties = self._container.get_container_properties()
        if getattr(container_properties, "public_access", None) is not None:
            raise RuntimeError("The validation Blob container must have public access disabled.")
        self._queue.get_queue_properties()
        self._check_schema()

    @classmethod
    def from_environment(cls) -> "AzureBasicValidationJobs":
        """Create cloud clients from secret settings and managed identity."""
        sql_connection = cls._database_url_from_environment()
        account_url = os.getenv("DVS_BLOB_ACCOUNT_URL", "").strip()
        queue_url = os.getenv("DVS_VALIDATION_QUEUE_URL", "").strip()
        container = os.getenv("DVS_VALIDATION_BLOB_CONTAINER", "validation-temporary").strip()
        if not all((account_url, queue_url, container)):
            raise RuntimeError(
                "Hosted validation requires DVS_BLOB_ACCOUNT_URL and DVS_VALIDATION_QUEUE_URL."
            )
        try:
            from azure.identity import DefaultAzureCredential
            from azure.storage.blob import BlobServiceClient
            from azure.storage.queue import QueueClient
            from sqlalchemy import create_engine
        except ImportError as exc:
            raise RuntimeError("Install the hosted Azure validation dependencies.") from exc
        credential = DefaultAzureCredential()
        return cls(
            engine=create_engine(sql_connection, pool_pre_ping=True, pool_recycle=1800),
            blob_service=BlobServiceClient(account_url=account_url, credential=credential),
            queue_client=QueueClient.from_queue_url(queue_url, credential=credential),
            container_name=container,
        )

    @staticmethod
    def _database_url_from_environment() -> str:
        sql_connection = os.getenv("DVS_AZURE_SQL_DATABASE_URL", "").strip()
        if not sql_connection:
            raise RuntimeError("Hosted validation requires DVS_AZURE_SQL_DATABASE_URL.")
        if not sql_connection.startswith("mssql+mssqlpython://"):
            raise RuntimeError("DVS_AZURE_SQL_DATABASE_URL must use the mssql+mssqlpython SQLAlchemy dialect.")
        return sql_connection

    @classmethod
    def migrate_from_environment(cls) -> None:
        """Apply idempotent job/outbox DDL as a deployment step, not at web startup."""
        from sqlalchemy import create_engine
        engine = create_engine(cls._database_url_from_environment(), pool_pre_ping=True)
        migrator = cls.__new__(cls)
        migrator._engine = engine
        try:
            migrator._create_schema()
        finally:
            engine.dispose()

    def _create_schema(self) -> None:
        from sqlalchemy import text

        statements = (
            "IF OBJECT_ID('dbo.validation_jobs', 'U') IS NULL CREATE TABLE dbo.validation_jobs ("
            "job_id varchar(32) NOT NULL PRIMARY KEY, owner_id nvarchar(256) NOT NULL, "
            "status varchar(16) NOT NULL, candidate_blob nvarchar(256) NOT NULL, "
            "template_blob nvarchar(256) NOT NULL, candidate_filename nvarchar(260) NOT NULL, "
            "template_filename nvarchar(260) NOT NULL, selected_checks nvarchar(max) NOT NULL, "
            "operation_id varchar(32) NULL, "
            "progress_stage varchar(32) NOT NULL DEFAULT 'checking_workbooks', "
            "result_json nvarchar(max) NULL, error_code varchar(32) NULL, error_message nvarchar(500) NULL, "
            "created_at datetime2 NOT NULL DEFAULT SYSUTCDATETIME(), "
            "updated_at datetime2 NOT NULL DEFAULT SYSUTCDATETIME(), "
            "expires_at datetime2 NULL);",
            "IF COL_LENGTH('dbo.validation_jobs','progress_stage') IS NULL "
            "ALTER TABLE dbo.validation_jobs ADD progress_stage varchar(32) "
            "NOT NULL CONSTRAINT df_validation_jobs_progress_stage DEFAULT 'checking_workbooks';",
            "IF COL_LENGTH('dbo.validation_jobs','operation_id') IS NULL "
            "ALTER TABLE dbo.validation_jobs ADD operation_id varchar(32) NULL;",
            "IF OBJECT_ID('dbo.validation_job_outbox', 'U') IS NULL CREATE TABLE dbo.validation_job_outbox ("
            "job_id varchar(32) NOT NULL PRIMARY KEY, created_at datetime2 NOT NULL DEFAULT SYSUTCDATETIME());",
            "IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.validation_jobs') "
            "AND name='ix_validation_jobs_owner_status') "
            "CREATE INDEX ix_validation_jobs_owner_status ON dbo.validation_jobs(owner_id, status);",
            "IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.validation_jobs') "
            "AND name='ux_validation_jobs_owner_operation') "
            "CREATE UNIQUE INDEX ux_validation_jobs_owner_operation "
            "ON dbo.validation_jobs(owner_id,operation_id) WHERE operation_id IS NOT NULL;",
            "IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.validation_jobs') "
            "AND name='ix_validation_jobs_status') "
            "CREATE INDEX ix_validation_jobs_status ON dbo.validation_jobs(status, updated_at);",
            "IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=OBJECT_ID('dbo.validation_jobs') "
            "AND name='ix_validation_jobs_expiry') "
            "CREATE INDEX ix_validation_jobs_expiry ON dbo.validation_jobs(expires_at) INCLUDE(status);",
        )
        with self._engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

    def _check_schema(self) -> None:
        from sqlalchemy import text
        with self._engine.connect() as connection:
            connection.execute(text(
                "SELECT TOP (0) job_id,owner_id,status FROM dbo.validation_jobs"
            ))

    def validate_request(self, request: BasicValidationRequest) -> None:
        validate_basic_request(request)

    def find_operation(self, owner_id: str, operation_id: str) -> str | None:
        """Return the durable job already accepted for this owner's request token."""
        from sqlalchemy import text

        self._purge_expired()
        with self._engine.connect() as connection:
            row = connection.execute(text(
                "SELECT job_id FROM dbo.validation_jobs "
                "WHERE owner_id=:owner AND operation_id=:operation "
                "AND (expires_at IS NULL OR expires_at>SYSUTCDATETIME())"
            ), {"owner": owner_id, "operation": operation_id}).first()
        return row.job_id if row else None

    def _purge_expired(self) -> None:
        from sqlalchemy import text
        stale_uploads = []
        expired_jobs = []
        with self._engine.begin() as connection:
            stale_uploads = connection.execute(text(
                "SELECT candidate_blob,template_blob FROM dbo.validation_jobs "
                "WHERE status='uploading' AND updated_at<DATEADD(minute,-10,SYSUTCDATETIME())"
            )).fetchall()
            expired_jobs = connection.execute(text(
                "SELECT job_id,candidate_blob,template_blob FROM dbo.validation_jobs "
                "WHERE expires_at IS NOT NULL AND expires_at<SYSUTCDATETIME() "
                "AND status IN ('complete','failed','cancelled')"
            )).fetchall()
            connection.execute(text(
                "UPDATE dbo.validation_jobs SET status='failed',error_code='service_error',"
                "error_message=:message,updated_at=SYSUTCDATETIME(),"
                "expires_at=DATEADD(second,:ttl,SYSUTCDATETIME()) WHERE status='uploading' "
                "AND updated_at<DATEADD(minute,-10,SYSUTCDATETIME())"
            ), {"message": _SERVICE_ERROR.message, "ttl": _RESULT_TTL_SECONDS})
        for row in stale_uploads:
            self._delete_blob(row.candidate_blob)
            self._delete_blob(row.template_blob)
        for row in expired_jobs:
            candidate_removed = self._delete_blob(row.candidate_blob)
            template_removed = self._delete_blob(row.template_blob)
            if not (candidate_removed and template_removed):
                continue
            with self._engine.begin() as connection:
                connection.execute(text(
                    "DELETE FROM dbo.validation_job_outbox WHERE job_id=:job"
                ), {"job": row.job_id})
                connection.execute(text(
                    "DELETE FROM dbo.validation_jobs WHERE job_id=:job "
                    "AND expires_at<SYSUTCDATETIME() AND status IN ('complete','failed','cancelled')"
                ), {"job": row.job_id})

    def purge_expired(self) -> None:
        """Remove terminal result rows after their active-flow retention window."""
        self._purge_expired()

    def _dispatch_outbox(self, limit: int = 20) -> None:
        """At-least-once queue send; duplicate delivery is safe because job claim is conditional."""
        from sqlalchemy import text

        with self._engine.connect() as connection:
            rows = connection.execute(text(
                "SELECT TOP (:limit) job_id FROM dbo.validation_job_outbox ORDER BY created_at"
            ), {"limit": limit}).fetchall()
        for (job_id,) in rows:
            payload = validation_queue_message(job_id)
            # Queue jobs must not disappear just because the worker was offline.
            self._queue.send_message(payload, time_to_live=-1)
            with self._engine.begin() as connection:
                connection.execute(text("DELETE FROM dbo.validation_job_outbox WHERE job_id=:job_id"), {"job_id": job_id})

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str:
        return self._submit(owner_id, request, replace_active=False)

    def replace(
        self,
        owner_id: str,
        request: BasicValidationRequest,
        operation_id: str | None = None,
    ) -> str:
        """Replace the owner's active job, deduplicating concurrent request retries."""
        return self._submit(
            owner_id,
            request,
            replace_active=True,
            operation_id=operation_id,
        )

    def _submit(
        self,
        owner_id: str,
        request: BasicValidationRequest,
        *,
        replace_active: bool,
        operation_id: str | None = None,
    ) -> str:
        from sqlalchemy import text

        # BasicValidationApplication validates the request at the API boundary
        # before delegating to submit; avoid parsing/decompressing 100 MB uploads twice.
        self._purge_expired()
        job_id = uuid4().hex
        candidate_blob, template_blob = f"{job_id}/candidate", f"{job_id}/template"
        candidate_bytes = _decode_upload(request.candidate_contents)
        template_bytes = _decode_upload(request.template_contents)
        replaced_blobs = []
        # Reserve owner and service capacity before storing any upload bytes.
        with self._engine.begin() as connection:
            connection.execute(text("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"))
            if operation_id is not None:
                existing = connection.execute(text(
                    "SELECT job_id FROM dbo.validation_jobs WITH (UPDLOCK,HOLDLOCK) "
                    "WHERE owner_id=:owner AND operation_id=:operation"
                ), {"owner": owner_id, "operation": operation_id}).first()
                if existing:
                    return existing.job_id
            owner_jobs = connection.execute(text(
                "SELECT job_id,candidate_blob,template_blob FROM dbo.validation_jobs WITH (UPDLOCK,HOLDLOCK) "
                "WHERE owner_id=:owner AND status IN ('uploading','queued','running')"
            ), {"owner": owner_id}).fetchall()
            if owner_jobs and not replace_active:
                raise BasicValidationBusyError(
                    "This user already has a validation in progress.",
                    active_job_id=str(owner_jobs[0].job_id),
                )
            if owner_jobs:
                connection.execute(text(
                    "DELETE FROM dbo.validation_job_outbox WHERE job_id IN ("
                    "SELECT job_id FROM dbo.validation_jobs WITH (UPDLOCK,HOLDLOCK) "
                    "WHERE owner_id=:owner AND status IN ('uploading','queued','running'))"
                ), {"owner": owner_id})
                connection.execute(text(
                    "UPDATE dbo.validation_jobs SET status='cancelled',error_code='cancelled',"
                    "error_message='A new validation was started, so this validation was cancelled.',"
                    "updated_at=SYSUTCDATETIME(),expires_at=DATEADD(second,:ttl,SYSUTCDATETIME()) "
                    "WHERE owner_id=:owner AND status IN ('uploading','queued','running')"
                ), {"owner": owner_id, "ttl": _RESULT_TTL_SECONDS})
                replaced_blobs = [
                    (row.candidate_blob, row.template_blob)
                    for row in owner_jobs
                ]
            active_count = connection.execute(text(
                "SELECT COUNT_BIG(*) FROM dbo.validation_jobs WITH (UPDLOCK,HOLDLOCK) "
                "WHERE status IN ('uploading','queued','running')"
            )).scalar_one()
            if active_count >= _MAX_ACTIVE_JOBS:
                raise BasicValidationBusyError("The validation service is busy. Try again shortly.")
            connection.execute(text(
                "INSERT INTO dbo.validation_jobs(job_id,owner_id,status,candidate_blob,template_blob,"
                "candidate_filename,template_filename,selected_checks,operation_id,progress_stage) VALUES "
                "(:job,:owner,'uploading',:candidate,:template,:candidate_name,:template_name,:checks,:operation,'checking_workbooks')"
            ), {
                "job": job_id, "owner": owner_id, "candidate": candidate_blob, "template": template_blob,
                "candidate_name": request.candidate_filename or "final workbook.xlsx",
                "template_name": request.template_filename or "template.xlsx",
                "checks": json.dumps(list(request.selected_checks)),
                "operation": operation_id,
            })
        for previous_candidate, previous_template in replaced_blobs:
            self._delete_blob(previous_candidate)
            self._delete_blob(previous_template)
        try:
            self._container.upload_blob(candidate_blob, candidate_bytes, overwrite=False)
            self._container.upload_blob(template_blob, template_bytes, overwrite=False)
            with self._engine.begin() as connection:
                ready = connection.execute(text(
                    "UPDATE dbo.validation_jobs SET status='queued',updated_at=SYSUTCDATETIME() "
                    "WHERE job_id=:job AND status='uploading'"
                ), {"job": job_id})
                if ready.rowcount != 1:
                    raise RuntimeError("The validation upload reservation expired before it was queued.")
                # SQL outbox insert commits atomically with readiness for dispatch.
                connection.execute(text("INSERT INTO dbo.validation_job_outbox(job_id) VALUES (:job)"), {"job": job_id})
            try:
                self._dispatch_outbox(limit=1)
            except Exception:
                # Durable outbox remains for the worker dispatcher to retry.
                _LOGGER.warning("Validation job queue dispatch deferred", extra={"job_id": job_id})
            return job_id
        except Exception:
            with self._engine.begin() as connection:
                connection.execute(text(
                    "UPDATE dbo.validation_jobs SET status='failed',error_code='service_error',"
                    "error_message=:message,updated_at=SYSUTCDATETIME(),"
                    "expires_at=DATEADD(second,:ttl,SYSUTCDATETIME()) WHERE job_id=:job AND status='uploading'"
                ), {"message": _SERVICE_ERROR.message, "job": job_id, "ttl": _RESULT_TTL_SECONDS})
                connection.execute(text("DELETE FROM dbo.validation_job_outbox WHERE job_id=:job"), {"job": job_id})
            self._delete_blob(candidate_blob)
            self._delete_blob(template_blob)
            raise

    def _delete_blob(self, name: str) -> bool:
        try:
            self._container.delete_blob(name, delete_snapshots="include")
            return True
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404:
                return True
            _LOGGER.warning("Temporary validation upload cleanup failed", extra={"blob_ref": name})
            return False

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll:
        from sqlalchemy import text
        with self._engine.connect() as connection:
            row = connection.execute(text(
                "SELECT status,result_json,error_code,error_message,progress_stage,"
                "CASE WHEN expires_at IS NOT NULL AND expires_at<=SYSUTCDATETIME() THEN 1 ELSE 0 END "
                "FROM dbo.validation_jobs "
                "WHERE job_id=:job AND owner_id=:owner"
            ), {"job": job_id, "owner": owner_id}).first()
        if not row:
            return BasicValidationPoll(complete=True, error=BasicValidationJobError(
                "service_error", "We could not find this validation. Upload your workbooks and try again."
            ))
        status, result_json, error_code, error_message, progress_stage, is_expired = row
        if is_expired:
            return BasicValidationPoll(complete=True, error=BasicValidationJobError(
                "service_error", "We could not find this validation. Upload your workbooks and try again."
            ))
        stage = progress_stage if progress_stage in {CHECKING_WORKBOOKS, RUNNING_CHECKS} else CHECKING_WORKBOOKS
        if status == "uploading":
            # A concurrent tab can attach to this owner-scoped reservation while
            # the first request is still writing the uploads to Blob Storage.
            # It is active work, not a completed service failure.
            return BasicValidationPoll(complete=False, stage=stage)
        if status in {"queued", "running"}:
            # Polling is also a recovery opportunity for a temporarily unavailable dispatcher.
            try:
                self._dispatch_outbox()
            except Exception:
                pass
            return BasicValidationPoll(complete=False, stage=stage)
        if status == "complete" and result_json:
            return BasicValidationPoll(complete=True, result=BasicValidationResult.from_dict(json.loads(result_json)), stage=stage)
        return BasicValidationPoll(complete=True, error=BasicValidationJobError(
            error_code if error_code in {"service_error", "input_error", "cancelled"} else "service_error",
            error_message or _SERVICE_ERROR.message,
        ), stage=stage)

    def cancel(self, owner_id: str, job_id: str) -> bool:
        from sqlalchemy import text
        with self._engine.begin() as connection:
            result = connection.execute(text(
                "UPDATE dbo.validation_jobs SET status='cancelled', error_code='cancelled', "
                "error_message='Validation was cancelled. Upload your workbook again to start a new validation.', "
                "updated_at=SYSUTCDATETIME(), expires_at=DATEADD(second,:ttl,SYSUTCDATETIME()) "
                "WHERE job_id=:job AND owner_id=:owner AND status IN ('uploading','queued','running')"
            ), {"job": job_id, "owner": owner_id, "ttl": _RESULT_TTL_SECONDS})
            if result.rowcount != 1:
                return False
            connection.execute(text("DELETE FROM dbo.validation_job_outbox WHERE job_id=:job"), {"job": job_id})
            blobs = connection.execute(text(
                "SELECT candidate_blob,template_blob FROM dbo.validation_jobs WHERE job_id=:job"
            ), {"job": job_id}).first()
        if blobs:
            self._delete_blob(blobs[0])
            self._delete_blob(blobs[1])
        return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Hosted validation job database migration")
    parser.add_argument("--migrate", action="store_true", help="apply idempotent Azure SQL schema")
    args = parser.parse_args()
    if not args.migrate:
        parser.error("Use --migrate for the controlled database migration step.")
    AzureBasicValidationJobs.migrate_from_environment()


if __name__ == "__main__":
    main()
