"""Developer section view for the protected activity log."""

from __future__ import annotations

from dash import dcc, html

from application.audit_log import AuditLogPage, DEFAULT_TIME_RANGE
from components.validation_service import (
    build_action_group,
    build_data_table,
    build_download_button,
    build_page_grid,
    build_page_heading,
    build_pagination,
    build_primary_button,
    build_select,
)


_RULE_LABELS = {
    "formula_difference": "Formula difference",
    "sheet_structure": "Structure difference",
    "formula_error": "Formula error",
    "unexpected_formula": "Unexpected formula",
}
_RANGE_OPTIONS = [
    {"label": "Last 24 hours", "value": "24h"},
    {"label": "Last 7 days (default)", "value": "7d"},
    {"label": "Last 30 days", "value": "30d"},
]
_RANGE_LABELS = {option["value"]: option["label"] for option in _RANGE_OPTIONS}


def _size_label(size: int | None) -> str:
    if size is None:
        return ""
    if size < 1024:
        return f"{size} bytes"
    return f"{size / (1024 * 1024):.1f} MB" if size >= 1024 * 1024 else f"{size / 1024:.1f} KB"


def _event_details(event) -> str:
    details = []
    if event.target_id:
        label = f" ({event.target_label})" if event.target_label else ""
        details.append(f"Control: {event.target_id}{label}")
    if event.input_value:
        details.append(f"Entered: {event.input_value}")
    if event.error_message:
        details.append(f"Shown to user: {event.error_message}")
    if event.session_id:
        details.append(f"Session: {event.session_id[:12]}")
    if event.user_agent:
        details.append(f"Browser: {event.user_agent[:120]}")
    if event.filename:
        details.append(event.filename)
        if event.file_size_bytes is not None:
            details.append(_size_label(event.file_size_bytes))
    if event.file_sha256:
        details.append(f"SHA-256 {event.file_sha256}")
    if event.status:
        details.append(f"Status: {event.status}")
    if event.checks_selected:
        details.append("Checks: " + ", ".join(_RULE_LABELS.get(code, code) for code in event.checks_selected))
    if event.error_counts:
        details.extend(
            f"{_RULE_LABELS.get(code, code)}: {count} errors"
            for code, count in event.error_counts.items()
        )
    if event.correlation_id:
        details.append(f"Reference: {event.correlation_id}")
    if event.application_version:
        details.append(f"Application version: {event.application_version}")
    return "; ".join(details)


def _page_window(page: int, page_count: int, range_key: str) -> list[dict]:
    if page_count <= 7:
        numbers = list(range(1, page_count + 1))
    elif page <= 4:
        numbers = [1, 2, 3, 4, 5, None, page_count]
    elif page >= page_count - 3:
        numbers = [1, None, *range(page_count - 4, page_count + 1)]
    else:
        numbers = [1, None, page - 1, page, page + 1, None, page_count]
    return [
        {"ellipsis": True} if number is None else {
            "number": number,
            "href": f"/developer/logs?page={number}&range={range_key}",
            "current": number == page,
        }
        for number in numbers
    ]


def build_audit_logs_page(log_page: AuditLogPage):
    rows = [
        [
            event.occurred_at,
            event.actor_email or "Signed-out user",
            event.event_type.replace("_", " ").title(),
            event.page_path,
            _event_details(event),
        ]
        for event in log_page.events
    ]
    content = [
        dcc.Link("Back to home", href="/", className="govuk-back-link"),
        build_page_heading(
            "Activity logs",
            intro=f"Recent user and service activity for the selected period. Logs are retained for 30 days. Selected period: {_RANGE_LABELS.get(log_page.range_key, _RANGE_LABELS[DEFAULT_TIME_RANGE])}.",
            hint="Logs include ordinary text entered in selected fields and errors shown to users. Email addresses, submission IDs and credential-like values are redacted. Workbook contents and cell values are not recorded.",
        ),
        html.Form(
            [
                build_select(
                    "audit-log-time-range",
                    "Time range",
                    _RANGE_OPTIONS,
                    value=log_page.range_key,
                    hint="Choose a period to filter the table and the export.",
                    name="range",
                ),
                build_action_group(
                    [
                        build_primary_button("Apply time range", type="submit"),
                        build_download_button(
                            "Download logs as Parquet",
                            href=f"/developer/logs/export?range={log_page.range_key}",
                            filename=f"validation-service-activity-logs-{log_page.range_key}.parquet",
                            secondary=True,
                        ),
                    ]
                ),
            ],
            action="/developer/logs",
            method="get",
        ),
        html.P(
            f"Showing {len(log_page.events):,} of {log_page.total:,} events. Page {log_page.page} of {log_page.page_count}.",
            className="govuk-body",
        ),
    ]
    if rows:
        content.append(build_data_table(
            ["Timestamp (UTC)", "User", "Activity", "Page", "Details"],
            rows,
            caption="Validation Service activity log",
        ))
        pagination = build_pagination(
            _page_window(log_page.page, log_page.page_count, log_page.range_key),
            previous={"href": f"/developer/logs?page={log_page.page - 1}&range={log_page.range_key}", "page": log_page.page - 1}
            if log_page.page > 1 else None,
            next={"href": f"/developer/logs?page={log_page.page + 1}&range={log_page.range_key}", "page": log_page.page + 1}
            if log_page.page < log_page.page_count else None,
        )
        if pagination is not None:
            content.append(pagination)
    else:
        content.append(html.P("There are no activity events to show yet.", className="govuk-body"))
    content.append(dcc.Link("Refresh logs", href=f"/developer/logs?page={log_page.page}&range={log_page.range_key}", className="govuk-link"))
    return build_page_grid(content)
