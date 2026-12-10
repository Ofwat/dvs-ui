"""Dash presentation for the public flow; no lookup or validation rules live here."""

from typing import Any

from dash import dcc, html

from components.summary_list import build_summary_list
from components.validation_service import (
    build_action_group,
    build_back_link,
    build_data_table,
    build_download_button,
    build_error_summary,
    build_file_upload,
    build_notification_banner,
    build_page_heading,
    build_primary_button,
    build_progress_region,
    build_secondary_button,
    build_text_input,
)

from .state_machine import FlowContext, FlowState
from .navigation import back_path_for_context


PUBLIC_FLOW_PATH = "/public-flow"
PUBLIC_FLOW_ENTRY_PATH = f"{PUBLIC_FLOW_PATH}/start"
PUBLIC_FLOW_START_PATH = f"{PUBLIC_FLOW_PATH}/submission-id"


def _finding_table(rule_code: str, findings: list[dict[str, Any]]):
    if rule_code == "sheet_structure":
        headers = ["Sheet", "Expected", "Found", "Explanation"]
        rows = [
            [
                event.get("sheet_name") or "",
                event.get("expected_value") or "No sheet",
                event.get("actual_value") or "No sheet",
                event.get("description") or "",
            ]
            for event in findings
        ]
    elif rule_code == "formula_error":
        headers = ["Sheet", "Cell", "Error", "Explanation"]
        rows = [
            [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                "No cached value" if event.get("type") == "not_run" else event.get("actual_value") or "",
                (
                    "Recalculate the workbook to update the formula output."
                    if event.get("type") == "not_run"
                    else "Cached formula returns an error."
                ),
            ]
            for event in findings
        ]
    elif rule_code == "formula_difference":
        headers = ["Sheet", "Cell", "Expected", "Found", "Explanation"]
        rows = [
            [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                event.get("expected_value") or "",
                event.get("actual_value") or "",
                _with_full_stop(event.get("description") or ""),
            ]
            for event in findings
        ]
    elif rule_code == "unexpected_formula":
        headers = ["Sheet", "Cell", "Formula found", "Explanation"]
        rows = [
            [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                event.get("actual_value") or "",
                "A formula was used where a value was expected.",
            ]
            for event in findings
        ]
    else:
        headers = ["Sheet", "Cell", "Details", "Actual value", "Expected value"]
        rows = [
            [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                event.get("description") or "",
                event.get("actual_value") or "",
                event.get("expected_value") or "",
            ]
            for event in findings
        ]
    return headers, rows


def _with_full_stop(text: str) -> str:
    text = text.strip()
    return text if not text or text.endswith((".", "!", "?")) else f"{text}."


def _result_page(context: FlowContext, validation_result: dict[str, Any] | None):
    result_back_path = back_path_for_context(context)
    result_back_link = build_back_link(href=result_back_path) if result_back_path else None
    if not validation_result or validation_result.get("status") == "service_error":
        return html.Div(
            [
                *([result_back_link] if result_back_link else []),
                build_page_heading("Validation results"),
                build_notification_banner(
                    "Results are no longer available",
                    "Upload your workbook again to run the validation checks.",
                    kind="failure",
                ),
                build_action_group(
                    [build_primary_button("Start another submission", element_id="reset-public-flow")]
                ),
            ]
        )
    result = validation_result or {}
    status = result.get("status")
    if status == "passed":
        page_title = "Validation complete"
        banner_title = "Your workbook passed all validation checks"
        banner_message = (
            f"{context.workbook_filename} passed all four validation checks. No issues were found."
            if not result.get("warning_count")
            else f"{context.workbook_filename} passed all four validation checks. Review the warnings in the check status table."
        )
        banner_kind = "success"
    elif status == "failed":
        page_title = "Your workbook needs changes"
        error_count = result.get("error_count", 0)
        issue_text = "issue" if error_count == 1 else "issues"
        banner_title = f"{error_count} {issue_text} found"
        banner_message = (
            f"{context.workbook_filename} needs changes. Select a linked check below to see what to fix "
            "or why a check could not run, then upload a corrected workbook."
        )
        banner_kind = "failure"
    else:
        page_title = "Some checks could not be run"
        banner_title = "Validation could not be completed"
        banner_message = f"Some checks could not be completed for {context.workbook_filename}. Select a check below to see details."
        banner_kind = "failure"

    events_by_rule: dict[str, list[dict[str, Any]]] = {}
    for event in result.get("events", []):
        events_by_rule.setdefault(event["rule_code"], []).append(event)

    outcome_rows = []
    for item in result.get("outcomes", []):
        has_details = bool(events_by_rule.get(item["rule_code"]))
        check_name = (
            dcc.Link(
                item["label"],
                href=f"{PUBLIC_FLOW_PATH}/results/{item['rule_code']}",
                className="govuk-link",
            )
            if has_details
            else item["label"]
        )
        row = [
            check_name,
            {
                "passed": "Passed",
                "issues": "Issues found",
                "warning": "Passed with warnings",
                "not_run": "Not run",
            }.get(item["status"], "Not run"),
            str(item["issue_count"]),
            str(item["processed_count"]),
        ]
        outcome_rows.append(row)

    action_items = []
    if status == "failed":
        action_items.append(
            build_primary_button(
                "Upload a corrected workbook",
                element_id="upload-corrected-public-workbook",
            )
        )
        action_items.append(
            build_secondary_button("Download results (CSV)", element_id="public-validation-download-button")
        )
    else:
        action_items.append(
            build_primary_button("Download results (CSV)", element_id="public-validation-download-button")
        )
    if status == "passed":
        action_items.append(
            build_secondary_button("Start another submission", element_id="reset-public-flow")
        )
    elif status == "failed":
        action_items.append(
            build_secondary_button("Start another submission", element_id="reset-public-flow")
        )

    children = [
        *([result_back_link] if result_back_link else []),
        build_page_heading(page_title),
        build_notification_banner(banner_title, banner_message, kind=banner_kind),
        html.H2("Check status", className="govuk-heading-m"),
        build_data_table(
            ["Check", "Status", "Issues", "Items checked"],
            outcome_rows,
            caption="Validation check results",
            first_column_is_row_header=True,
        ),
    ]

    return html.Div(
        [
            *children,
            dcc.Download(id="public-validation-download"),
            build_action_group(action_items),
        ]
    )


def _result_detail_page(
    rule_code: str,
    context: FlowContext,
    validation_result: dict[str, Any],
):
    outcome = next(
        (item for item in validation_result.get("outcomes", []) if item["rule_code"] == rule_code),
        None,
    )
    if outcome is None:
        return html.Div(
            [
                build_page_heading("Check results not found"),
                html.P("Return to the validation results and select a check.", className="govuk-body"),
                build_back_link("Back to validation results", href=f"{PUBLIC_FLOW_PATH}/{context.state.value.replace('_', '-') }"),
            ]
        )

    events = [
        event for event in validation_result.get("events", []) if event.get("rule_code") == rule_code
    ]
    cell_formula_cache_not_run = [
        event
        for event in events
        if rule_code == "formula_error"
        and event.get("type") == "not_run"
        and event.get("sheet_name")
        and event.get("cell_reference")
    ]
    findings = [event for event in events if event.get("type") in {"error", "warning"}]
    findings.extend(cell_formula_cache_not_run)
    cell_cache_event_ids = {id(event) for event in cell_formula_cache_not_run}
    not_run = [
        event for event in events
        if event.get("type") == "not_run" and id(event) not in cell_cache_event_ids
    ]
    if findings:
        heading = outcome["label"]
        finding_count = len(findings)
        finding_label = "finding" if finding_count == 1 else "findings"
        message = f"{context.workbook_filename} has {finding_count} {finding_label} for this check."
    elif not_run:
        heading = outcome["label"]
        message = f"This check could not be run. {not_run[0]['description']}"
    else:
        heading = f"{outcome['label']} results"
        message = f"No issues were found for {context.workbook_filename}."

    result_path = (
        f"{PUBLIC_FLOW_PATH}/needs-changes"
        if context.state is FlowState.NEEDS_CHANGES
        else f"{PUBLIC_FLOW_PATH}/success"
    )
    children = [
        build_back_link("Back to validation results", href=result_path),
        build_page_heading(heading),
        html.P(message, className="govuk-body"),
        html.H2("Check status", className="govuk-heading-m"),
        build_data_table(
            ["Status", "Issues", "Items checked" if rule_code == "sheet_structure" else "Cells checked"],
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
        finding_headers, finding_rows = _finding_table(rule_code, findings)
        children.extend(
            [
                html.H2("Findings", className="govuk-heading-m"),
                build_data_table(
                    finding_headers,
                    finding_rows,
                    caption=f"{outcome['label']} findings",
                ),
            ]
        )
    if not_run:
        children.extend(
            [
                html.H2("Why this check was not run", className="govuk-heading-m"),
                html.Ul([html.Li(event["description"]) for event in not_run], className="govuk-list"),
            ]
        )
    return html.Div(children)


def build_public_flow_page(
    screen: str,
    context: FlowContext,
    validation_result: dict[str, Any] | None = None,
):
    back_path = back_path_for_context(context)
    back_link = build_back_link(href=back_path) if back_path else None

    if (
        screen.startswith("results/")
        and context.state in {FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES}
        and validation_result
        and validation_result.get("status") != "service_error"
    ):
        return _result_detail_page(screen.removeprefix("results/"), context, validation_result)

    if screen == "submission-found" and context.state is FlowState.SUBMISSION_FOUND and context.submission:
        submission = context.submission
        return html.Div(
            [
                *([back_link] if back_link else []),
                build_page_heading("Submission found", hint="Check these details before you upload your workbook."),
                build_summary_list(
                    [
                        {"key": "Submission ID", "value": submission.submission_id},
                        {"key": "Process", "value": submission.process_name},
                        {"key": "Period", "value": submission.period},
                        {"key": "Company", "value": submission.company_name},
                        {"key": "Template", "value": submission.template_filename},
                    ]
                ),
                build_action_group(
                    [
                        build_download_button(
                            "Download template",
                            f"/submission-files/{submission.submission_id}/template",
                            filename=submission.template_filename,
                            secondary=True,
                        ),
                        build_primary_button("Continue to upload", element_id="continue-public-upload"),
                    ],
                    stacked=True,
                ),
            ]
        )

    if screen == "upload-workbook" and context.state in {FlowState.UPLOAD_WORKBOOK, FlowState.SERVICE_ERROR}:
        error = context.error or None
        parts = [
            build_page_heading("Upload your workbook", hint="Upload the completed Excel workbook for this submission."),
            build_error_summary(
                "There is a problem",
                ([{"message": error, "field_id": "public-workbook-upload-label-input"}] if error else []),
                element_id="public-workbook-error-summary",
                hidden=not error,
            ),
        ]
        parts.extend(
            [
                build_file_upload(
                    "Excel workbook (.xlsx)",
                    "public-workbook-upload",
                    accept=".xlsx",
                    error=error,
                ),
                build_action_group(
                    [build_primary_button("Check workbook", element_id="check-public-workbook")]
                ),
            ]
        )
        return html.Div([*([back_link] if back_link else []), *parts])

    if screen == "checking-workbook" and context.state is FlowState.VALIDATING:
        return html.Div(
            [
                *([back_link] if back_link else []),
                build_page_heading("Checking your workbook", hint="We are running the validation checks for this submission."),
                build_progress_region(
                    "Checking your workbook",
                    value=None,
                    element_id="public-validation-progress",
                    interval_ms=1000,
                    interval_enabled=True,
                    cancel_button_id="cancel-public-validation",
                ),
            ]
        )

    if screen in {"success", "needs-changes"} and context.state in {FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES}:
        return _result_page(context, validation_result)

    if screen == "closed" and context.state is FlowState.SUBMISSION_CLOSED:
        return html.Div(
            [
                *([back_link] if back_link else []),
                build_page_heading("This submission is closed"),
                html.P("Contact the person who asked you to submit this workbook if you think you should still be able to submit it.", className="govuk-body"),
                build_action_group(
                    [
                        build_secondary_button(
                            "Enter another submission ID",
                            element_id="reset-public-flow",
                        )
                    ]
                ),
            ]
        )

    error = context.error or None
    parts = [
        *([back_link] if back_link else []),
        build_page_heading(
            "Enter your submission ID",
            hint="Enter the ID from your submission invitation. For local testing, use aaaa-bbbb-cccc-1234.",
        ),
    ]
    if error:
        parts.append(
            build_error_summary(
                "There is a problem",
                [{"message": error, "field_id": "submission-id"}],
                element_id="public-submission-id-error-summary",
            )
        )
    parts.extend(
        [
            build_text_input("submission-id", "Submission ID", value=context.submission_id or None, error=error),
            build_action_group([build_primary_button("Continue", element_id="submit-public-submission-id")]),
        ]
    )
    return html.Div(parts)
