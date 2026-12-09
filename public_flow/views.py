"""Dash presentation for the public flow; no lookup or validation rules live here."""

from typing import Any

from dash import dcc, html

from components.summary_list import build_summary_list
from components.validation_service import (
    build_action_group,
    build_error_summary,
    build_file_upload,
    build_notification_banner,
    build_page_heading,
    build_primary_button,
    build_progress_region,
    build_text_input,
    build_validation_results,
)

from .state_machine import FlowContext, FlowState


PUBLIC_FLOW_PATH = "/public-flow"
PUBLIC_FLOW_ENTRY_PATH = f"{PUBLIC_FLOW_PATH}/start"
PUBLIC_FLOW_START_PATH = f"{PUBLIC_FLOW_PATH}/submission-id"


def _result_page(context: FlowContext, validation_result: dict[str, Any] | None):
    if not validation_result or validation_result.get("status") == "service_error":
        return html.Div(
            [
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
        title = "Validation complete"
        message = "All four validation checks passed."
    elif status == "failed":
        title = "Your workbook needs changes"
        message = f"{result.get('error_count', 0)} issues found. Review the results and upload a corrected workbook."
    else:
        title = "Some checks could not be run"
        message = "Review the check statuses and reasons below before you rely on this result."

    outcomes = [
        [
            item["label"],
            {"passed": "Passed", "issues": "Issues found", "warning": "Passed with warnings", "not_run": "Not run"}[item["status"]],
            str(item["issue_count"]),
            str(item["processed_count"]),
        ]
        for item in result.get("outcomes", [])
    ]
    findings = [
        [event.get("rule_label", event["rule_code"]), event.get("sheet_name") or "", event.get("cell_reference") or "", event["description"]]
        for event in result.get("events", [])
        if event.get("type") in {"error", "warning"}
    ]
    not_run = [
        f"{event.get('rule_label', event['rule_code'])}: {event['description']}"
        for event in result.get("events", [])
        if event.get("type") == "not_run"
    ]
    return html.Div(
        [
            build_page_heading("Validation results"),
            build_validation_results(
                title,
                message,
                context.workbook_filename,
                outcomes,
                findings,
                not_run,
                download_button_id="public-validation-download-button",
                section_id="public-validation-results-section",
                heading_id="public-validation-results-heading",
            ),
            dcc.Download(id="public-validation-download"),
            build_action_group(
                (
                    [
                        build_primary_button(
                            "Upload a corrected workbook",
                            element_id="upload-corrected-public-workbook",
                        ),
                        dcc.Link(
                            "Start another submission",
                            href=PUBLIC_FLOW_ENTRY_PATH,
                            className="govuk-link",
                        ),
                    ]
                    if status == "failed"
                    else [build_primary_button("Start another submission", element_id="reset-public-flow")]
                )
            ),
        ]
    )


def build_public_flow_page(
    screen: str,
    context: FlowContext,
    validation_result: dict[str, Any] | None = None,
):
    if screen == "submission-found" and context.state is FlowState.SUBMISSION_FOUND and context.submission:
        submission = context.submission
        return html.Div(
            [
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
                html.P(
                    dcc.Link(
                        f"Download {submission.template_filename}",
                        href=f"/submission-files/{submission.submission_id}/template",
                        className="govuk-link",
                    ),
                    className="govuk-body",
                ),
                build_action_group(
                    [build_primary_button("Continue to upload", element_id="continue-public-upload")]
                ),
            ]
        )

    if screen == "upload-workbook" and context.state in {FlowState.UPLOAD_WORKBOOK, FlowState.SERVICE_ERROR}:
        error = context.error or None
        parts = [
            build_page_heading("Upload your workbook", hint="Upload the completed Excel workbook for this submission."),
        ]
        if error:
            parts.append(
                build_error_summary(
                    "There is a problem",
                    [{"message": error, "field_id": "public-workbook-upload-label-input"}],
                    element_id="public-workbook-error-summary",
                )
            )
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
        return html.Div(parts)

    if screen == "checking-workbook" and context.state is FlowState.VALIDATING:
        return html.Div(
            [
                build_page_heading("Checking your workbook", hint="We are running the validation checks for this submission."),
                build_progress_region(
                    "Checking your workbook",
                    value=None,
                    element_id="public-validation-progress",
                    interval_ms=1000,
                    interval_enabled=True,
                ),
            ]
        )

    if screen in {"success", "needs-changes"} and context.state in {FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES}:
        return _result_page(context, validation_result)

    if screen == "closed" and context.state is FlowState.SUBMISSION_CLOSED:
        return html.Div(
            [
                build_page_heading("This submission is closed"),
                html.P("Contact the person who asked you to submit this workbook if you think you should still be able to submit it.", className="govuk-body"),
                dcc.Link("Enter another submission ID", href=PUBLIC_FLOW_ENTRY_PATH, className="govuk-link"),
            ]
        )

    error = context.error or None
    parts = [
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
