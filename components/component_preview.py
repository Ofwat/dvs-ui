"""Single-page visual and interaction check for Validation Service components."""

from __future__ import annotations

from dash import MATCH, Input, Output, dcc, html

from components.header import build_auth_widget
from components.radios import build_radio_group
from components.validation_service import (
    build_action_group,
    build_back_link,
    build_checkbox_group,
    build_data_table,
    build_destructive_link,
    build_error_summary,
    build_file_upload,
    build_notification_banner,
    build_pagination,
    build_page_heading,
    build_page_section,
    build_primary_button,
    build_progress_region,
    build_select,
    build_service_footer,
    build_status_tag,
    build_template_download_link,
    build_text_input,
    build_textarea,
    build_update_banner,
    build_warning_button,
    build_warning_text,
)


def format_component_preview_state(
    process_name: str | None,
    period: str | None,
    checks: list[str] | None,
    status: str | None,
    workbook_filename: str | None,
    radio_value: str | None = None,
) -> str:
    """Build a concise live summary used to verify controls on the preview page."""
    selected_checks = ", ".join(checks or []) or "none selected"
    selected_status = status or "none selected"
    filename = workbook_filename or "no file selected"
    return (
        f"Process: {process_name or 'not entered'}; "
        f"period: {period or 'not entered'}; "
        f"checks: {selected_checks}; "
        f"status: {selected_status}; "
        f"radio: {radio_value or 'none selected'}; "
        f"workbook: {filename}."
    )


def build_component_preview(*, version: str = "development"):
    """Render the one-off component gallery; this is not a product journey page."""
    check_options = [
        {"label": "Formula errors", "value": "formula-errors"},
        {"label": "Formula differences", "value": "formula-differences"},
        {"label": "Unexpected formulas", "value": "unexpected-formulas"},
        {"label": "Workbook structure", "value": "workbook-structure"},
    ]
    status_options = [
        {"label": "Open", "value": "open"},
        {"label": "Closed", "value": "closed"},
    ]
    return html.Div(
        [
            dcc.Store(id="component-preview-status-store"),
            build_page_heading(
                "Reusable components preview",
                intro="Developer preview",
                hint="Use this page to check the shared Validation Service components and their basic interactions.",
            ),
            html.Div(
                "This is a component test page. No submission is created and no workbook is validated.",
                className="govuk-inset-text",
            ),
            build_page_section(
                "Signed-in account row example",
                [
                    html.P(
                        "Example account display for an authenticated user.",
                        className="govuk-hint",
                    ),
                    html.Div(
                        build_auth_widget(
                            {
                                "signed_in": True,
                                "display_name": "Leonhard Euler",
                                "organisation_name": "Anglian Water",
                            },
                            logout_button_id="component-preview-logout-example",
                        ),
                        className="govuk-service-navigation__item",
                    ),
                ],
            ),
            build_page_section(
                "Text fields and messages",
                [
                    build_text_input(
                        "component-preview-process",
                        "Process name",
                        hint="Free text. For example, Annual Performance Review.",
                    ),
                    build_text_input(
                        "component-preview-period",
                        "Submission period",
                        hint="For example, 2026 to 2027.",
                    ),
                    build_text_input(
                        "component-preview-submission-id",
                        "Submission ID",
                        hint="Enter the ID from your submission invitation.",
                        error="Enter a valid submission ID.",
                    ),
                    build_textarea(
                        "component-preview-problem",
                        "What went wrong?",
                        hint="Describe what you were trying to do.",
                    ),
                    build_error_summary(
                        "There is a problem",
                        [
                            {
                                "message": "Enter a valid submission ID.",
                                "field_id": "component-preview-submission-id",
                            }
                        ],
                        element_id="component-preview-error-summary",
                    ),
                ],
            ),
            build_page_section(
                "Choices and status",
                [
                    build_checkbox_group(
                        "Select validation checks",
                        "component-preview-checks",
                        check_options,
                        hint="Select all checks that should run.",
                    ),
                    build_select(
                        "component-preview-status",
                        "Submission status",
                        status_options,
                        placeholder="Choose a status",
                        store_id="component-preview-status-store",
                    ),
                    build_status_tag("Open", status="open"),
                    html.Span(" ", className="govuk-!-padding-right-2"),
                    build_status_tag("Closed", status="closed"),
                ],
            ),
            build_page_section(
                "Radio component demonstration",
                [
                    html.P(
                        "Demonstration only. Radio questions are not currently in the submission mockup.",
                        className="govuk-hint",
                    ),
                    build_radio_group(
                        "Choose one option",
                        "component-preview-radio",
                        [
                            {"label": "Option A", "value": "option-a"},
                            {"label": "Option B", "value": "option-b"},
                        ],
                    ),
                ],
            ),
            build_page_section(
                "Actions across separate groups",
                [
                    html.P(
                        "These action groups are separate. Shared styles set the spacing between groups and between their controls.",
                        className="govuk-hint",
                    ),
                    build_action_group(
                        [
                            build_primary_button("Continue", element_id="component-preview-group-one-continue"),
                            build_back_link("Back", href="#component-preview-top"),
                        ],
                        element_id="component-preview-action-group-one",
                    ),
                    html.P(
                        "Example page content between the two action groups.",
                        className="govuk-body",
                    ),
                    build_action_group(
                        [
                            build_template_download_link(
                                "AFW_APR.xlsx",
                                href="#component-preview-template-spacing",
                            ),
                            build_primary_button("Save changes", element_id="component-preview-group-two-save"),
                        ],
                        element_id="component-preview-action-group-two",
                    ),
                ],
                element_id="component-preview-action-spacing",
            ),
            build_page_section(
                "File uploads and actions",
                [
                    build_file_upload(
                        "Excel workbook (.xlsx)",
                        {"type": "component-preview-upload", "index": "workbook"},
                        accept=".xlsx",
                        hint="Choose the completed workbook to upload.",
                    ),
                    build_file_upload(
                        "Rules YAML file",
                        {"type": "component-preview-upload", "index": "yaml"},
                        accept=".yaml,.yml",
                        hint="Admin upload example: .yaml or .yml.",
                    ),
                    build_action_group(
                        [
                            build_template_download_link(
                                "AFW_APR.xlsx",
                                href="#component-preview-template",
                            ),
                            build_primary_button("Continue", element_id="component-preview-continue"),
                            build_back_link("Back", href="#component-preview-top"),
                        ],
                    ),
                ],
                element_id="component-preview-file-actions",
            ),
            build_page_section(
                "Management tables and company actions",
                [
                    html.H3("Manage submissions", className="govuk-heading-m"),
                    build_data_table(
                        ["Submission ID", "Process name", "Period", "Created", "Status", "Action"],
                        [
                            [
                                "aaaa-bbbb-ccc-2135",
                                "Annual Performance Review",
                                "2026 to 2027",
                                "1 December 2026",
                                "Open",
                                html.A("Manage", href="#component-preview-manage-apr", className="govuk-link"),
                            ],
                            [
                                "dddd-eeee-ffff-2343",
                                "Quarterly Data",
                                "2025 to 2026 Q2",
                                "3 November 2026",
                                "Open",
                                html.A("Manage", href="#component-preview-manage-qd", className="govuk-link"),
                            ],
                        ],
                        caption="Configured submissions",
                    ),
                    html.H3("Companies for Annual Performance Review", className="govuk-heading-m"),
                    build_data_table(
                        ["Company", "Email or domain", "Template", "Actions"],
                        [
                            [
                                "Anglian Water",
                                "*@anglianwater.co.uk",
                                "AFW_APR.xlsx",
                                html.A("Edit", href="#component-preview-edit-company", className="govuk-link"),
                            ],
                            [
                                "Thames Water",
                                "*@thameswater.co.uk",
                                "TMS_APR.xlsx",
                                html.A("Edit", href="#component-preview-edit-company-thames", className="govuk-link"),
                            ],
                        ],
                        caption="Configured companies",
                    ),
                ],
                element_id="component-preview-management-tables",
            ),
            build_page_section(
                "Pagination",
                [
                    html.P(
                        "Use pagination to move through a long list of similar items. "
                        "Do not use it to move through a step-by-step form.",
                        className="govuk-body",
                    ),
                    build_pagination(
                        [
                            {"number": 1, "href": "#component-preview-page-1"},
                            {"ellipsis": True},
                            {"number": 4, "href": "#component-preview-page-4"},
                            {"number": 5, "href": "#component-preview-page-5", "current": True},
                            {"number": 6, "href": "#component-preview-page-6"},
                            {"ellipsis": True},
                            {"number": 10, "href": "#component-preview-page-10"},
                        ],
                        previous={"href": "#component-preview-page-4"},
                        next={"href": "#component-preview-page-6"},
                    ),
                ],
                element_id="component-preview-pagination",
            ),
            build_page_section(
                "Edit company",
                [
                    html.P(
                        "dddd-eeee-ffff-2343 — Quarterly Data for 2025 to 2026, Quarter 2",
                        className="govuk-hint",
                    ),
                    html.H3("Company details", className="govuk-heading-m"),
                    build_text_input(
                        "component-preview-edit-company-name",
                        "Company name",
                        value="Anglian Water",
                    ),
                    build_text_input(
                        "component-preview-edit-company-email",
                        "Email address",
                        value="*@anglianwater.co.uk",
                    ),
                    build_file_upload(
                        "Excel template (.xlsx)",
                        {"type": "component-preview-edit-template", "index": "anglian"},
                        accept=".xlsx",
                        current_filename="AFW_QD.xlsx",
                    ),
                    build_template_download_link(
                        "AFW_QD.xlsx",
                        href="#component-preview-edit-template-download",
                    ),
                    build_action_group(
                        [
                            build_primary_button("Save changes", element_id="component-preview-save-company"),
                            html.A("Cancel", href="#component-preview-cancel-company", className="govuk-link"),
                            build_destructive_link(
                                "Remove this company",
                                href="#component-preview-remove-company",
                            ),
                        ],
                    ),
                ],
                element_id="component-preview-edit-company",
            ),
            build_page_section(
                "Remove Anglian Water?",
                [
                    html.P(
                        "This will remove the company and its template assignment from this submission.",
                        className="govuk-body",
                    ),
                    build_warning_text("The company will no longer be able to use this submission."),
                    build_action_group(
                        [
                            build_warning_button(
                                "Remove company",
                                element_id="component-preview-remove-company-confirm",
                            ),
                            html.A(
                                "Cancel and return",
                                href="#component-preview-edit-company",
                                className="govuk-link",
                            ),
                        ],
                    ),
                ],
                element_id="component-preview-remove-company-confirmation",
            ),
            build_page_section(
                "Outcomes, progress and results",
                [
                    build_notification_banner(
                        "Validation complete",
                        "Your workbook passed all validation checks.",
                        kind="success",
                    ),
                    build_notification_banner(
                        "Your workbook needs changes",
                        "123 issues found. Download the issue report, fix the workbook and upload it again.",
                        kind="failure",
                    ),
                    build_update_banner(
                        "Update available",
                        "A new version is ready to download. Your current version will keep working if you choose not to update now.",
                        [build_primary_button("Download update", element_id="component-preview-update")],
                        element_id="component-preview-update-banner",
                    ),
                    html.H3("Shared progress component", className="govuk-heading-m"),
                    html.P(
                        "The same shared component supports unknown and estimated progress. "
                        "The first example uses the browser's indeterminate progress state; "
                        "the second loops to demonstrate changing completion values.",
                        className="govuk-body",
                    ),
                    build_progress_region(
                        "Checking workbook (duration unknown)",
                        value=None,
                        element_id="component-preview-progress-indeterminate",
                    ),
                    build_progress_region(
                        "Checking workbook (estimated progress preview)",
                        value=10,
                        element_id="component-preview-progress",
                        interval_ms=400,
                        interval_enabled=True,
                    ),
                    html.H3(
                        "Validation results for AFW_QD.xlsx",
                        className="govuk-heading-m",
                    ),
                    html.H4("Formula differences", className="govuk-heading-s"),
                    html.P("Examples of issues found in this workbook.", className="govuk-body"),
                    build_data_table(
                        ["Sheet", "Cell", "Expected", "Found", "Explanation"],
                        [
                            ["A1", "B2", "=SUM(A1:A2)", "=A1+A2", "Formula changed."],
                            ["A3", "F4", "=A1", "15", "Formula removed."],
                            ["Input_O1", "AB21", "1002", "=1002", "Formula added."],
                        ],
                        caption="Formula difference examples",
                    ),
                ],
            ),
            html.Div(
                "Select controls above to see their current values here.",
                id="component-preview-feedback",
                role="status",
                className="govuk-inset-text",
                **{"aria-live": "polite"},
            ),
            build_service_footer(
                help_href="#component-preview-help",
                report_href="#component-preview-report",
                source_href="#component-preview-source",
                version=version,
            ),
        ],
        id="component-preview-top",
        className="app-component-preview",
    )


def register_component_preview_callbacks(app):
    @app.callback(
        Output("component-preview-progress-progress", "value"),
        Input("component-preview-progress-tick", "n_intervals"),
    )
    def animate_preview_progress(tick):
        # Cycle between 5 and 95 so the preview demonstrates ongoing work.
        return str(5 + ((tick * 7) % 91))

    @app.callback(
        Output("component-preview-feedback", "children"),
        Input("component-preview-process", "value"),
        Input("component-preview-period", "value"),
        Input("component-preview-checks", "data"),
        Input("component-preview-status-store", "data"),
        Input({"type": "component-preview-upload", "index": "workbook"}, "filename"),
        Input("component-preview-radio", "data"),
    )
    def update_preview_feedback(
        process_name,
        period,
        checks,
        status,
        workbook_filename,
        radio_value,
    ):
        return format_component_preview_state(
            process_name,
            period,
            checks,
            status,
            workbook_filename,
            radio_value,
        )


