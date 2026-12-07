"""Dash presentation for the public flow; no lookup or validation rules live here."""

from dash import dcc, html

from components.summary_list import build_summary_list
from components.validation_service import (
    build_action_group,
    build_error_summary,
    build_file_upload,
    build_notification_banner,
    build_page_heading,
    build_primary_button,
    build_text_input,
    build_warning_text,
)

from .state_machine import FlowContext, FlowState


PUBLIC_FLOW_PATH = "/submit"
PUBLIC_FLOW_START_PATH = f"{PUBLIC_FLOW_PATH}/submission-id"


def _demo_notice():
    return html.Div(
        [
            html.H2("Demonstration only", className="govuk-heading-s"),
            html.P(
                "This flow uses a sample submission and checks that an XLSX file can be opened. It does not run configured validation rules.",
                className="govuk-body",
            ),
        ],
        className="govuk-inset-text",
    )


def build_public_flow_page(screen: str, context: FlowContext):
    notice = _demo_notice()

    if screen == "submission-found" and context.state is FlowState.SUBMISSION_FOUND and context.submission:
        submission = context.submission
        return html.Div(
            [
                build_page_heading("Submission found", hint="Check these details before you upload your workbook."),
                notice,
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
                        href="/demo-files/AFW_QD_demo.xlsx",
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
            notice,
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

    if screen == "success" and context.state is FlowState.SUCCEEDED:
        return html.Div(
            [
                build_page_heading("Workbook check complete"),
                notice,
                build_notification_banner(
                    "Demo flow complete",
                    f"The demo opened {context.workbook_filename} successfully. No submission validation rules were run.",
                    kind="success",
                ),
                build_action_group(
                    [
                        build_primary_button(
                            "Start another submission",
                            element_id="reset-public-flow",
                        )
                    ]
                ),
            ]
        )

    if screen == "closed" and context.state is FlowState.SUBMISSION_CLOSED:
        return html.Div(
            [
                build_page_heading("This submission is closed"),
                notice,
                html.P("Contact the person who asked you to submit this workbook if you think you should still be able to submit it.", className="govuk-body"),
                dcc.Link("Enter another submission ID", href=PUBLIC_FLOW_START_PATH, className="govuk-link"),
            ]
        )

    error = context.error or None
    parts = [
        build_page_heading(
            "Enter your submission ID",
            hint="Enter the ID from your submission invitation. For this demonstration, use aaaa-bbbb-cccc-1234.",
        ),
        notice,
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
