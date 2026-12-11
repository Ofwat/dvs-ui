"""Flask adapter for trusted audit events and browser interaction metadata."""

from __future__ import annotations

import base64
import binascii
import hashlib
from uuid import uuid4, uuid5, NAMESPACE_URL
from urllib.parse import urlsplit

from flask import Blueprint, current_app, has_app_context, has_request_context, jsonify, request, session

from application.audit_log import AuditEvent
from services.identity.web import current_principal


_CLIENT_EVENT_TYPES = {"click", "control_change"}
_MAX_EVENT_BODY_BYTES = 8 * 1024
_HASH_CHUNK_CHARACTERS = 1024 * 1024  # divisible by 4 for base64 decoding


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
    """Accept bounded same-origin click/change events without client identity fields."""
    blueprint = Blueprint("audit_log", __name__)

    @blueprint.post("/audit/interaction")
    def record_interaction():
        origin = request.headers.get("Origin", "")
        parsed_origin = urlsplit(origin)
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
        if event_type not in _CLIENT_EVENT_TYPES:
            return "", 400
        candidate_page_path = payload.get("page_path", "")
        parsed_page = urlsplit(candidate_page_path) if isinstance(candidate_page_path, str) else None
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
            referrer = urlsplit(request.headers.get("Referer", ""))
            page_path = (
                referrer.path
                if referrer.netloc.casefold() == request.host.casefold() and referrer.path.startswith("/")
                else ""
            )
        file_size = payload.get("file_size_bytes")
        if isinstance(file_size, bool) or not isinstance(file_size, int) or file_size < 0:
            file_size = None
        record_request_event(
            event_type,
            page_path=page_path,
            target_id=payload.get("target_id", "") if isinstance(payload.get("target_id"), str) else "",
            target_type=payload.get("target_type", "") if isinstance(payload.get("target_type"), str) else "",
            filename=payload.get("filename", "") if isinstance(payload.get("filename"), str) else "",
            file_size_bytes=file_size,
        )
        return jsonify({"stored": True}), 202

    server.register_blueprint(blueprint)
