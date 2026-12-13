"""Flask adapter for trusted audit events and browser interaction metadata."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import tempfile
from uuid import uuid4, uuid5, NAMESPACE_URL
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, has_app_context, has_request_context, jsonify, request, send_file, session

from application.audit_log import AuditEvent, DEFAULT_TIME_RANGE, TIME_RANGE_PRESETS, _safe_input_value, _safe_user_text
from services.identity.web import current_principal


_CLIENT_EVENT_TYPES = {"click", "control_change", "user_error_displayed"}
_MAX_EVENT_BODY_BYTES = 8 * 1024
_HASH_CHUNK_CHARACTERS = 1024 * 1024  # divisible by 4 for base64 decoding
_AUDIT_EXPORT_MAX_AGE_SECONDS = 60 * 60


def cleanup_stale_audit_exports(root: str | None = None, *, now: float | None = None) -> None:
    """Remove interrupted exports created by this service from the OS temp folder."""
    import time

    directory = os.fspath(root or tempfile.gettempdir())
    cutoff = (time.time() if now is None else now) - _AUDIT_EXPORT_MAX_AGE_SECONDS
    try:
        for name in os.listdir(directory):
            if not name.startswith("validation-service-logs-") or not name.endswith(".parquet"):
                continue
            path = os.path.join(directory, name)
            try:
                if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                    os.unlink(path)
            except OSError:
                continue
    except OSError:
        return
def _session_id() -> str:
    value = session.get("audit_session_id")
    if not isinstance(value, str) or not value or len(value) > 64:
        value = uuid4().hex
        session["audit_session_id"] = value
    return value


def record_request_event(
    event_type: str,
    *,
    page_path: str | None = None,
    target_id: str = "",
    target_type: str = "",
    target_label: str = "",
    input_value: str = "",
    error_message: str = "",
    filename: str = "",
    file_size_bytes: int | None = None,
    file_sha256: str = "",
    status: str = "",
    checks_selected: tuple[str, ...] = (),
    error_counts: dict[str, int] | None = None,
    correlation_id: str = "",
    event_id: str = "",
) -> None:
    """Record one server-observed event; diagnostic failures never break a user flow."""
    if not has_app_context():
        return
    audit_api = current_app.extensions.get("audit_log_api")
    if audit_api is None:
        return
    principal = current_principal()
    try:
        audit_api.record(AuditEvent(
            event_type=event_type,
            actor_id=principal.subject if principal else "",
            actor_email=principal.email if principal else "",
            session_id=_session_id() if has_request_context() else "",
            page_path=page_path if page_path is not None else (request.path if has_request_context() else ""),
            target_id=target_id,
            target_type=target_type,
            target_label=target_label,
            input_value=input_value,
            error_message=error_message,
            filename=filename,
            file_size_bytes=file_size_bytes,
            file_sha256=file_sha256,
            status=status,
            checks_selected=checks_selected,
            error_counts=error_counts or {},
            correlation_id=correlation_id,
            event_id=event_id or (
                uuid5(
                    NAMESPACE_URL,
                    f"validation-service:{event_type}:{correlation_id}:{target_id}:{filename}:{status}",
                ).hex
                if correlation_id and event_type.startswith("validation_")
                else ""
            ),
            user_agent=request.headers.get("User-Agent", "") if has_request_context() else "",
            application_version=(
                current_app.config.get("APPLICATION_VERSION", "") if has_app_context() else ""
            ),
        ))
    except Exception as exc:
        current_app.logger.warning("Could not store activity event (%s)", type(exc).__name__)


def upload_diagnostics(contents: str | None, filename: str | None) -> tuple[str, int | None, str]:
    """Return basename, decoded size and SHA-256 without holding a second full file copy."""
    safe_filename = ""
    if isinstance(filename, str):
        safe_filename = filename.replace("\\", "/").rsplit("/", 1)[-1][:255]
    if not isinstance(contents, str) or not contents:
        return safe_filename, None, ""
    _header, separator, payload = contents.partition(",")
    if not separator or not payload:
        return safe_filename, None, ""
    digest = hashlib.sha256()
    byte_count = 0
    try:
        for offset in range(0, len(payload), _HASH_CHUNK_CHARACTERS):
            chunk = payload[offset:offset + _HASH_CHUNK_CHARACTERS]
            decoded = base64.b64decode(chunk, validate=True)
            digest.update(decoded)
            byte_count += len(decoded)
    except (binascii.Error, ValueError):
        return safe_filename, None, ""
    return safe_filename, byte_count, digest.hexdigest()


def register_audit_routes(server) -> None:
    """Accept bounded browser events and provide local or admin activity exports."""
    cleanup_stale_audit_exports()
    blueprint = Blueprint("audit_log", __name__)

    @blueprint.get("/developer/logs/export")
    def export_logs():
        principal = current_principal()
        actor_role = (
            "admin"
            if current_app.config.get("APP_ENV") == "local"
            else principal.role if principal else None
        )
        if actor_role != "admin":
            abort(403)
        range_key = request.args.get("range", DEFAULT_TIME_RANGE)
        if range_key not in TIME_RANGE_PRESETS:
            range_key = DEFAULT_TIME_RANGE

        try:
            import pyarrow as pa
            import pyarrow.parquet as parquet

            schema = pa.schema([
                ("event_id", pa.string()),
                ("occurred_at_utc", pa.string()),
                ("event_type", pa.string()),
                ("actor_id", pa.string()),
                ("actor_email", pa.string()),
                ("session_id", pa.string()),
                ("page_path", pa.string()),
                ("target_id", pa.string()),
                ("target_type", pa.string()),
                ("target_label", pa.string()),
                ("input_value", pa.string()),
                ("error_message", pa.string()),
                ("filename", pa.string()),
                ("file_size_bytes", pa.int64()),
                ("file_sha256", pa.string()),
                ("status", pa.string()),
                ("checks_selected_json", pa.string()),
                ("error_counts_json", pa.string()),
                ("correlation_id", pa.string()),
                ("user_agent", pa.string()),
                ("application_version", pa.string()),
            ])
            file_descriptor, file_path = tempfile.mkstemp(prefix="validation-service-logs-", suffix=".parquet")
            os.close(file_descriptor)
            try:
                with pa.OSFile(file_path, "wb") as sink:
                    with parquet.ParquetWriter(sink, schema, compression="zstd") as writer:
                        batch = []
                        for event in current_app.extensions["audit_log_api"].iter_events(
                            actor_role=actor_role,
                            range_key=range_key,
                            batch_size=500,
                        ):
                            batch.append({
                                "event_id": event.event_id,
                                "occurred_at_utc": event.occurred_at,
                                "event_type": event.event_type,
                                "actor_id": event.actor_id,
                                "actor_email": event.actor_email,
                                "session_id": event.session_id,
                                "page_path": event.page_path,
                                "target_id": event.target_id,
                                "target_type": event.target_type,
                                "target_label": event.target_label,
                                "input_value": event.input_value,
                                "error_message": event.error_message,
                                "filename": event.filename,
                                "file_size_bytes": event.file_size_bytes,
                                "file_sha256": event.file_sha256,
                                "status": event.status,
                                "checks_selected_json": json.dumps(event.checks_selected, separators=(",", ":")),
                                "error_counts_json": json.dumps(dict(event.error_counts), separators=(",", ":")),
                                "correlation_id": event.correlation_id,
                                "user_agent": event.user_agent,
                                "application_version": event.application_version,
                            })
                            if len(batch) >= 500:
                                writer.write_table(pa.Table.from_pylist(batch, schema=schema))
                                batch.clear()
                        if batch:
                            writer.write_table(pa.Table.from_pylist(batch, schema=schema))
                response = send_file(
                    file_path,
                    mimetype="application/vnd.apache.parquet",
                    as_attachment=True,
                    download_name=f"validation-service-activity-logs-{range_key}.parquet",
                    conditional=False,
                    max_age=0,
                )
                response.headers["Cache-Control"] = "no-store"
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.call_on_close(lambda path=file_path: os.path.exists(path) and os.unlink(path))
                return response
            except Exception:
                if os.path.exists(file_path):
                    os.unlink(file_path)
                raise
        except Exception as exc:
            current_app.logger.warning("Could not export activity logs (%s)", type(exc).__name__)
            abort(500, description="The activity log export could not be created.")

    @blueprint.post("/audit/interaction")
    def record_interaction():
        origin = request.headers.get("Origin", "")
        try:
            parsed_origin = urlsplit(origin)
        except ValueError:
            return "", 400
        if (
            not origin
            or parsed_origin.netloc.casefold() != request.host.casefold()
            or parsed_origin.scheme not in {"http", "https"}
            or request.content_length is None
            or request.content_length > _MAX_EVENT_BODY_BYTES
        ):
            return "", 400
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return "", 400
        event_type = payload.get("event_type")
        if not isinstance(event_type, str) or event_type not in _CLIENT_EVENT_TYPES:
            return "", 400
        candidate_page_path = payload.get("page_path", "")
        try:
            parsed_page = urlsplit(candidate_page_path) if isinstance(candidate_page_path, str) else None
        except ValueError:
            parsed_page = None
        page_path = (
            parsed_page.path
            if parsed_page
            and not parsed_page.netloc
            and parsed_page.path.startswith("/")
            and not parsed_page.path.startswith("//")
            and "\\" not in parsed_page.path
            else ""
        )
        if not page_path:
            try:
                referrer = urlsplit(request.headers.get("Referer", ""))
            except ValueError:
                referrer = None
            page_path = (
                referrer.path
                if referrer
                and referrer.netloc.casefold() == request.host.casefold()
                and referrer.path.startswith("/")
                else ""
            )
        file_size = payload.get("file_size_bytes")
        if isinstance(file_size, bool) or not isinstance(file_size, int) or file_size < 0:
            file_size = None
        target_id = payload.get("target_id", "") if isinstance(payload.get("target_id"), str) else ""
        target_type = payload.get("target_type", "") if isinstance(payload.get("target_type"), str) else ""
        record_request_event(
            event_type,
            page_path=page_path,
            target_id=target_id,
            target_type=target_type,
            target_label=payload.get("target_label", "") if isinstance(payload.get("target_label"), str) else "",
            input_value=_safe_input_value(target_id, target_type, payload.get("input_value")),
            error_message=_safe_user_text(payload.get("error_message", ""), 500),
            filename=payload.get("filename", "") if isinstance(payload.get("filename"), str) else "",
            file_size_bytes=file_size,
        )
        return jsonify({"stored": True}), 202

    server.register_blueprint(blueprint)
