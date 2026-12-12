"""Upload and check-selection page for basic workbook validation."""

from __future__ import annotations

from dash import dcc, html

from components.validation_result_tables import format_not_run_reason, format_rule_findings
from components.validation_service import (
    build_action_group,
    build_checkbox_group,
    build_data_table,
    build_file_upload,
    build_notification_banner,
    build_page_heading,
    build_page_grid,
    build_page_section,
    build_paginated_data_table,
    build_primary_button,
    build_progress_region,
    build_validation_results,
    build_validation_check_status_table,
    validation_progress_message,
)
from application.basic_validation_models import DEFAULT_BASIC_CHECKS


CHECK_LABELS = (
    "Formula difference",
    "Structure difference",
    "Formula error",
    "Unexpected formula",
)
CHECK_OPTIONS = [
    {"label": label, "value": check_id}
    for check_id, label in zip(DEFAULT_BASIC_CHECKS, CHECK_LABELS, strict=True)
]


def build_basic_validation_form(
    *,
    errors: dict[str, str] | None = None,
    candidate_contents: str | None = None,
    candidate_filename: str | None = None,
    template_contents: str | None = None,
    template_filename: str | None = None,
    selected_checks: list[str] | None = None,
):
    errors = errors or {}
    selected_checks = selected_checks or []
    return html.Div(
        [
            build_page_heading(
                "Basic validation",
                intro="Upload your workbooks and choose checks",
                hint=(
                    "Upload a final Excel workbook and its template. Select one or more of the "
                    "four available checks. The two files must be 100 MB or smaller in total."
                ),
            ),
            build_page_section(
                "Upload files",
                [
                    build_file_upload(
                        "Final Excel workbook",
                        "basic-validation-final",
                        accept=".xlsx",
                        hint="Choose the completed workbook you want to check.",
                        error=errors.get("candidate_upload"),
                        contents=candidate_contents,
                        filename=candidate_filename,
                    ),
                    build_file_upload(
                        "Excel template",
                        "basic-validation-template",
                        accept=".xlsx",
                        hint="Choose the template the final workbook should follow.",
                        error=errors.get("template_upload"),
                        contents=template_contents,
                        filename=template_filename,
                    ),
                ],
            ),
            build_page_section(
                "Choose checks to run",
                [
                    build_checkbox_group(
                        "Validation checks",
                        "basic-validation-check-selection",
                        CHECK_OPTIONS,
                        value=selected_checks,
                        hint="Select all the checks you want to run.",
                        error=errors.get("checks"),
                    ),
                    html.P(
                        f"{len(selected_checks)} of {len(CHECK_OPTIONS)} checks selected.",
                        id="basic-validation-selection-summary",
                        className="govuk-body",
                    ),
                ],
            ),
            build_action_group(
                [build_primary_button("Start validation", element_id="basic-validation-start")]
            ),
        ],
        id="basic-validation-form-content",
    )


def build_basic_validation_content():
    return build_page_grid(
        [
            html.Div(id="basic-validation-error-summary"),
            html.Div(id="basic-validation-form", children=build_basic_validation_form()),
            build_progress_region(
                validation_progress_message("checking_workbooks"),
                value=0,
                element_id="basic-validation-progress",
                interval_ms=1000,
                interval_enabled=True,
                hidden=True,
                cancel_button_id="basic-validation-cancel",
            ),
            dcc.Store(id="basic-validation-job", storage_type="session"),
            dcc.Store(id="basic-validation-result-store", storage_type="memory"),
            dcc.Download(id="basic-validation-download"),
            html.Div(id="basic-validation-results"),
        ]
    )


def build_basic_validation_summary(result: dict):
    """Show the total outcome and links to the matching check detail views."""
    status = result["status"]
    error_count = int(result.get("error_count", 0))
    if status == "passed":
        title = "Validation results"
        message = "No issues were found in the selected checks."
        banner_kind = "success"
    elif status == "failed":
        title = "Your workbook needs changes"
        noun = "issue" if error_count == 1 else "issues"
        message = f"{error_count} {noun} found. Select a check to see the findings."
        banner_kind = "failure"
    else:
        title = "Validation finished with checks not run"
        message = "Some checks could not be run. Select a check to see the reason."
        banner_kind = "failure"

    status_table = build_validation_check_status_table(
        result.get("outcomes", []),
        result.get("events", []),
        link_for_rule=lambda rule_code, label: dcc.Link(
            label,
            href=f"#basic-validation-detail-{rule_code}",
            className="govuk-link app-preserve-scroll-link",
        ),
    )

    return build_validation_results(
        title,
        message,
        result["candidate_filename"],
        [],
        download_button_id="basic-validation-download-button",
        section_id="basic-validation-results-section",
        heading_id="basic-validation-results-heading",
        status_table=status_table,
    )


def build_basic_validation_detail(rule_code: str, result: dict):
    """Show one check's findings in the same table format as managed validation."""
    outcome = next(
        (item for item in result.get("outcomes", []) if item["rule_code"] == rule_code),
        None,
    )
    if outcome is None:
        return html.Div(
            [
                dcc.Link(
                    "Back to validation results",
                    href="#basic-validation-results",
                    className="govuk-back-link app-preserve-scroll-link",
                ),
                build_page_heading("Check results not found"),
                html.P("Return to the validation results and select a check.", className="govuk-body"),
            ]
        )

    events = [event for event in result.get("events", []) if event["rule_code"] == rule_code]
    cell_level_formula_not_run = [
        event
        for event in events
        if rule_code == "formula_error"
        and event["type"] == "not_run"
        and event.get("sheet_name")
        and event.get("cell_reference")
    ]
    findings = [event for event in events if event["type"] in {"error", "warning"}]
    findings.extend(cell_level_formula_not_run)
    not_run = [
        event
        for event in events
        if event["type"] == "not_run"
        and not (
            rule_code == "formula_error"
            and event.get("sheet_name")
            and event.get("cell_reference")
        )
    ]

    if findings:
        count = len(findings)
        noun = "finding" if count == 1 else "findings"
        message = f"{result['candidate_filename']} has {count} {noun} for this check."
    elif not_run:
        message = f"This check could not be run. {not_run[0]['description']}"
    else:
        message = f"No issues were found for {result['candidate_filename']}."

    checked_label = "Items checked" if rule_code == "sheet_structure" else "Cells checked"
    children = [
        dcc.Link(
            "Back to validation results",
            href="#basic-validation-results",
            className="govuk-back-link app-preserve-scroll-link",
        ),
        html.H2(outcome["label"], className="govuk-heading-xl"),
        html.P(message, className="govuk-body"),
        html.H2("Check status", className="govuk-heading-m"),
        build_data_table(
            ["Status", "Issues", checked_label],
            [[
                {
                    "passed": "Passed",
                    "issues": "Issues found",
                    "warning": "Passed with warnings",
                    "not_run": "Not run",
                }.get(outcome["status"], "Not run"),
                str(outcome["issue_count"]),
                str(outcome["processed_count"]),
            ]],
            caption=f"{outcome['label']} check status",
        ),
    ]
    if findings:
        headers, rows = format_rule_findings(rule_code, findings)
        children.extend(
            [
                html.H2("Findings", className="govuk-heading-m"),
                build_paginated_data_table(
                    headers,
                    rows,
                    caption=f"{outcome['label']} findings",
                    component_id=f"basic-validation-{rule_code}-findings",
                ),
            ]
        )
    if not_run:
        children.extend(
            [
                html.H2("Why this check was not run", className="govuk-heading-m"),
                html.Ul([html.Li(format_not_run_reason(event)) for event in not_run], className="govuk-list"),
            ]
        )
    return html.Div(children, id=f"basic-validation-detail-{rule_code}")
