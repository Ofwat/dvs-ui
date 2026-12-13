"""Stable application API for recording and querying service activity."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
import re
from typing import Mapping, Protocol
from uuid import uuid4


MAX_PAGE_SIZE = 50
DEFAULT_PAGE_SIZE = 20
RETENTION_DAYS = 30
DEFAULT_TIME_RANGE = "7d"
TIME_RANGE_PRESETS = {
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
}
_EVENT_TYPES = {
    "click", "control_change", "user_error_displayed", "page_view", "login_succeeded", "login_failed",
    "signed_out", "admin_change", "validation_started", "validation_rejected",
    "validation_completed", "validation_cancelled", "validation_service_error",
}
_RULE_CODES = {"formula_difference", "sheet_structure", "formula_error", "unexpected_formula"}
_EMAIL_VALUE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_SUBMISSION_ID_VALUE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_BEARER_VALUE = re.compile(r"(?i)\b(?:bearer\s+)?(?:eyJ[A-Za-z0-9_-]{20,}|[A-Za-z0-9_-]{32,})\b")
_NAMED_SECRET_VALUE = re.compile(
    r"(?i)\b(password|passwd|token|secret|api[_ -]?key|client[_ -]?secret)\s*[:=]\s*[^\s,;]+"
)
_SENSITIVE_CONTROL_IDS = {
    "submission-id", "problem-email", "new-company-email", "edit-company-email",
    "admin-email-pattern", "admin-existing-email-pattern", "admin-edit-email-pattern",
}
_LOGGABLE_TEXT_CONTROL_IDS = {
    "new-process-name", "new-submission-period", "new-company-name", "edit-company-name",
    "admin-process-name", "admin-period", "admin-company-name", "admin-existing-company-name",
    "admin-edit-process-name", "admin-edit-period", "admin-edit-company-name",
}


@dataclass(frozen=True)
class AuditEvent:
    event_type: str
    actor_id: str = ""
    actor_email: str = ""
    session_id: str = ""
    page_path: str = ""
    target_id: str = ""
    target_type: str = ""
    target_label: str = ""
    input_value: str = ""
    error_message: str = ""
    filename: str = ""
    file_size_bytes: int | None = None
    file_sha256: str = ""
    status: str = ""
    checks_selected: tuple[str, ...] = ()
    error_counts: Mapping[str, int] = field(default_factory=dict)
    correlation_id: str = ""
    user_agent: str = ""
    application_version: str = ""
    occurred_at: str = ""
    event_id: str = ""


@dataclass(frozen=True)
class AuditLogPage:
    events: tuple[AuditEvent, ...]
    page: int
    page_size: int
    total: int
    range_key: str = DEFAULT_TIME_RANGE

    @property
    def page_count(self) -> int:
        return max(1, (self.total + self.page_size - 1) // self.page_size)


class AuditLogRepository(Protocol):
    def append(self, event: AuditEvent) -> None: ...
    def list_page(self, page: int, page_size: int, start_at: str | None = None, end_at: str | None = None) -> AuditLogPage: ...
    def iter_range(self, start_at: str, end_at: str, batch_size: int = 500): ...


@dataclass(frozen=True)
class AuditLogApplication:
    """Record allowlisted activity and expose a paginated admin-only query."""

    repository: AuditLogRepository

    def record(self, event: AuditEvent) -> AuditEvent:
        normalized = _normalize_event(event)
        self.repository.append(normalized)
        return normalized

    def list_events(
        self,
        *,
        actor_role: str,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        range_key: str = DEFAULT_TIME_RANGE,
    ) -> AuditLogPage:
        if actor_role != "admin":
            raise PermissionError("Administrator access is required to view audit logs.")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            page = 1
        if isinstance(page_size, bool) or not isinstance(page_size, int):
            page_size = DEFAULT_PAGE_SIZE
        page_size = max(1, min(page_size, MAX_PAGE_SIZE))
        range_key, start_at, end_at = _time_range_bounds(range_key)
        result = self.repository.list_page(page, page_size, start_at, end_at)
        return AuditLogPage(
            tuple(_sanitize_event_for_read(event) for event in result.events),
            result.page,
            result.page_size,
            result.total,
            range_key,
        )

    def iter_events(self, *, actor_role: str, range_key: str = DEFAULT_TIME_RANGE, batch_size: int = 500):
        if actor_role != "admin":
            raise PermissionError("Administrator access is required to export audit logs.")
        if isinstance(batch_size, bool) or not isinstance(batch_size, int):
            batch_size = 500
        batch_size = max(1, min(batch_size, 2_000))
        _range_key, start_at, end_at = _time_range_bounds(range_key)
        return (
            _sanitize_event_for_read(event)
            for event in self.repository.iter_range(start_at, end_at, batch_size)
        )


def _time_range_bounds(range_key: str) -> tuple[str, str, str]:
    if not isinstance(range_key, str) or range_key not in TIME_RANGE_PRESETS:
        range_key = DEFAULT_TIME_RANGE
    end = datetime.now(timezone.utc)
    start = end - TIME_RANGE_PRESETS[range_key]
    return (
        range_key,
        start.strftime("%Y-%m-%d %H:%M:%S.%f"),
        end.strftime("%Y-%m-%d %H:%M:%S.%f"),
    )


def _bounded_text(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(character for character in value if ord(character) >= 32 and ord(character) != 127)[:limit]


def _safe_user_text(value: object, limit: int) -> str:
    text = _bounded_text(value, limit)
    text = _EMAIL_VALUE.sub("[email redacted]", text)
    text = _SUBMISSION_ID_VALUE.sub("[submission ID redacted]", text)
    text = _BEARER_VALUE.sub("[credential redacted]", text)
    return _NAMED_SECRET_VALUE.sub(lambda match: f"{match.group(1)}=[credential redacted]", text)


def _safe_page_path(value: object) -> str:
    path = _bounded_text(value, 512).split("?", 1)[0].split("#", 1)[0][:240]
    if path and (not path.startswith("/") or path.startswith("//")):
        return ""
    return _SUBMISSION_ID_VALUE.sub("[redacted]", path)


def _safe_correlation_id(event_type: str, value: object) -> str:
    correlation_id = _bounded_text(value, 128)
    # Admin changes use this field for a resource ID, not a correlation token.
    if event_type == "admin_change" and correlation_id:
        return "[redacted]"
    return _safe_user_text(correlation_id, 128)


def _sanitize_event_for_read(event: AuditEvent) -> AuditEvent:
    """Mask identifiers in older stored events as well as newly recorded events."""
    return replace(
        event,
        page_path=_safe_page_path(event.page_path),
        target_label=_safe_user_text(event.target_label, 160),
        input_value=_safe_input_value(event.target_id, event.target_type, event.input_value),
        error_message=_safe_user_text(event.error_message, 500),
        filename=_safe_user_text(event.filename, 255),
        correlation_id=_safe_correlation_id(event.event_type, event.correlation_id),
    )


def _safe_input_value(target_id: str, target_type: str, value: object) -> str:
    if target_id in _SENSITIVE_CONTROL_IDS:
        return "[redacted]" if isinstance(value, str) and value else ""
    if target_id not in _LOGGABLE_TEXT_CONTROL_IDS or target_type not in {"input:text", "textarea"}:
        return ""
    return _safe_user_text(value, 500)


def _normalize_event(event: AuditEvent) -> AuditEvent:
    if (
        not isinstance(event, AuditEvent)
        or not isinstance(event.event_type, str)
        or event.event_type not in _EVENT_TYPES
    ):
        raise ValueError("Unrecognised audit event.")
    path = _safe_page_path(event.page_path)
    filename = _safe_user_text(
        _bounded_text(event.filename, 1024).replace("\\", "/").rsplit("/", 1)[-1],
        255,
    )
    file_size = event.file_size_bytes
    if isinstance(file_size, bool) or not isinstance(file_size, int) or file_size < 0:
        file_size = None
    elif file_size > 9_223_372_036_854_775_807:
        file_size = 9_223_372_036_854_775_807
    digest = event.file_sha256.casefold() if isinstance(event.file_sha256, str) else ""
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        digest = ""
    counts = {}
    if isinstance(event.error_counts, Mapping):
        for key, value in event.error_counts.items():
            if isinstance(key, str) and key in _RULE_CODES and isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                counts[key] = min(value, 2_147_483_647)
    occurred_at = _bounded_text(event.occurred_at, 40) or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
    return AuditEvent(
        event_type=event.event_type,
        actor_id=_bounded_text(event.actor_id, 256),
        actor_email=_bounded_text(event.actor_email, 320),
        session_id=_bounded_text(event.session_id, 64),
        page_path=path,
        target_id=_bounded_text(event.target_id, 128),
        target_type=_bounded_text(event.target_type, 80),
        target_label=_safe_user_text(event.target_label, 160),
        input_value=_safe_input_value(
            _bounded_text(event.target_id, 128),
            _bounded_text(event.target_type, 80),
            event.input_value,
        ),
        error_message=_safe_user_text(event.error_message, 500),
        filename=filename,
        file_size_bytes=file_size,
        file_sha256=digest,
        status=_bounded_text(event.status, 80),
        checks_selected=tuple(
            code for code in event.checks_selected
            if isinstance(code, str) and code in _RULE_CODES
        ) if isinstance(event.checks_selected, (tuple, list)) else (),
        error_counts=counts,
        correlation_id=_safe_correlation_id(event.event_type, event.correlation_id),
        user_agent=_bounded_text(event.user_agent, 256),
        application_version=_bounded_text(event.application_version, 80),
        occurred_at=occurred_at,
        event_id=_bounded_text(event.event_id, 36) or str(uuid4()),
    )
