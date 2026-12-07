"""Static page compositions for checking the Validation Service flow mockup."""

from __future__ import annotations

from dash import dcc, html

from components.button_start import build_start_button
from components.summary_list import build_summary_list
from components.validation_service import (
    build_action_group,
    build_back_link,
    build_checkbox_group,
    build_data_table,
    build_destructive_link,
    build_error_summary,
    build_file_upload,
    build_notification_banner,
    build_page_heading,
    build_page_section,
    build_primary_button,
    build_progress_indicator,
    build_select,
    build_status_tag,
    build_template_download_link,
    build_text_input,
    build_textarea,
    build_warning_button,
    build_warning_text,
)
from public_flow.views import PUBLIC_FLOW_START_PATH


FLOW_PREVIEW_PATH = "/flow-preview"
FLOW_START_TARGET = PUBLIC_FLOW_START_PATH


def _actions(*children):
    return build_action_group(list(children))


def _result_page(title: str, headers: list[str], rows: list[list[str]]):
    return html.Div(
        [
            build_page_heading("Validation results for AFW_QD.xlsx"),
            html.H2(title, className="govuk-heading-m"),
            html.P("Examples of issues found in this workbook.", className="govuk-body"),
            build_data_table(headers, rows, caption=title),
            _actions(
                dcc.Link("Back to validation results", href=f"{FLOW_PREVIEW_PATH}/validation-failure", className="govuk-link"),
                dcc.Link("Upload a corrected workbook", href=f"{FLOW_PREVIEW_PATH}/upload-workbook", className="govuk-link"),
            ),
        ]
    )


def build_start_page():
    return html.Div(
        [
            build_page_heading(
                "Validation Service",
                hint="Check your Excel workbook against the validation rules for your submission.",
            ),
            build_start_button("Start now", address=FLOW_START_TARGET),
        ]
    )


def build_help_page():
    return html.Div(
        [
            build_page_heading(
                "Help with the Validation Service",
                hint="Use this service to check your workbook against the template for your submission.",
            ),
            build_page_section(
                "Find your submission ID",
                [html.P("Use the ID in your submission invitation. If you cannot find it, contact the person who asked you to submit a workbook.", className="govuk-body")],
            ),
            build_page_section(
                "Choose and upload a workbook",
                [html.P("Open your submission, download the listed template, complete it, then upload the finished Excel workbook (.xlsx).", className="govuk-body")],
            ),
            build_page_section(
                "Understand your results",
                [html.P("If your workbook passes, download the validation report. If it has issues, download the issue report, fix the workbook and upload it again.", className="govuk-body")],
            ),
            build_page_section(
                "Contact us",
                [
                    html.P("Include your submission ID, file name and application version if you contact support.", className="govuk-body"),
                    html.A("Contact the Validation Service support team", href="mailto:help@example.gov.uk", className="govuk-link"),
                ],
            ),
        ]
    )


def build_report_problem_page():
    return html.Div(
        [
            build_page_heading(
                "Report a problem with this page",
                hint="Tell us what you were trying to do and what went wrong. We’ll include this page and the application version in your report.",
            ),
            build_textarea("problem-trying-to-do", "What were you trying to do?", hint="Describe what you were doing."),
            build_textarea("problem-what-went-wrong", "What went wrong?", hint="Describe the problem."),
            build_text_input("problem-email", "Email address (optional)", hint="Enter your email address."),
            _actions(build_primary_button("Send report"), build_back_link("Back", href=f"{FLOW_PREVIEW_PATH}/start")),
        ]
    )


def build_submission_id_page(*, value: str | None = None, error: bool = False):
    error_text = "The submission ID is not valid. Check the ID and try again." if error else None
    heading = build_page_heading(
        "Enter your submission ID",
        hint="Enter the ID from your submission invitation. If you do not have it, contact the person who asked you to submit this workbook.",
    )
    parts = []
    if error:
        parts.append(
            build_error_summary(
                "There is a problem",
                [{"message": error_text, "field_id": "submission-id"}],
                element_id="submission-id-error-summary",
            )
        )
    parts.extend(
        [
            heading,
            build_text_input("submission-id", "Submission ID", value=value, error=error_text),
            _actions(
                build_primary_button("Continue"),
                build_back_link("Back", href=f"{FLOW_PREVIEW_PATH}/start"),
            ),
        ]
    )
    return html.Div(parts)


def build_submission_found_page():
    return html.Div(
        [
            build_page_heading("Submission found", hint="Check these details before you upload your workbook."),
            build_summary_list(
                [
                    {"key": "Submission ID", "value": "aaaa-bbbb-cccc-1234"},
                    {"key": "Process", "value": "Quarterly Data"},
                    {"key": "Period", "value": "2026 to 2027, Quarter 2"},
                    {"key": "Company", "value": "Anglian Water"},
                    {"key": "Template", "value": "AFW_QD.xlsx"},
                ]
            ),
            _actions(
                build_template_download_link("AFW_QD.xlsx", href="#template"),
                build_primary_button("Continue to upload"),
                dcc.Link("Change submission ID", href=f"{FLOW_PREVIEW_PATH}/find-submission-id", className="govuk-link"),
            ),
        ]
    )


def build_upload_workbook_page(*, error: bool = False):
    error_text = "Select an Excel workbook (.xlsx) file." if error else None
    heading = build_page_heading("Upload your workbook", intro="Quarterly Data · 2026 to 2027, Quarter 2 · Anglian Water")
    parts = []
    if error:
        parts.append(
            build_error_summary(
                "There is a problem",
                [{"message": error_text, "field_id": "workbook-upload-label-input"}],
                element_id="workbook-error-summary",
            )
        )
    parts.extend(
        [
            heading,
            html.P("Template for this submission: AFW_QD.xlsx", className="govuk-body"),
            build_action_group([build_template_download_link("AFW_QD.xlsx", href="#template")]),
            build_file_upload(
                "Excel workbook (.xlsx)",
                "workbook-upload",
                accept=".xlsx",
                error=error_text,
            ),
            _actions(
                build_primary_button("Check workbook"),
                build_back_link("Back", href=f"{FLOW_PREVIEW_PATH}/submission-found"),
            ),
        ]
    )
    return html.Div(parts)


def build_checking_page():
    return html.Div(
        [
            build_page_heading("Checking your workbook"),
            html.P("We’re checking AFW_QD.xlsx against the rules for this submission.", className="govuk-body"),
            build_progress_indicator("Checks in progress. Keep this page open while checks run. Your results will appear here when they are complete.", value=48, element_id="mockup-checking-progress"),
        ]
    )


def build_validation_success_page():
    return html.Div(
        [
            build_page_heading("Validation complete"),
            build_notification_banner("Your workbook passed all validation checks", "No issues were found.", kind="success"),
            build_summary_list(
                [
                    {"key": "File checked", "value": "AFW_QD.xlsx"},
                    {"key": "Issues found", "value": "0"},
                ]
            ),
            _actions(
                build_template_download_link("validation report", href="#validation-report"),
                dcc.Link("Return to submission", href=f"{FLOW_PREVIEW_PATH}/submission-found", className="govuk-link"),
            ),
        ]
    )


def build_validation_failure_page():
    issue_types = [
        "Formula errors",
        "Formula differences",
        "Unexpected formulas",
        "Workbook structure",
    ]
    return html.Div(
        [
            build_page_heading("Your workbook needs changes"),
            build_notification_banner(
                "123 issues found",
                "The issue report shows what needs fixing and where. Fix the issues in AFW_QD.xlsx, then upload a corrected workbook.",
                kind="failure",
            ),
            html.H2("Issue types", className="govuk-heading-m"),
            html.Ul([html.Li(dcc.Link(name, href=f"{FLOW_PREVIEW_PATH}/results-{name.lower().replace(' ', '-')}", className="govuk-link")) for name in issue_types], className="govuk-list"),
            _actions(
                build_template_download_link("issue report", href="#issue-report"),
                dcc.Link("Upload corrected workbook", href=f"{FLOW_PREVIEW_PATH}/upload-workbook", className="govuk-link"),
            ),
        ]
    )


def build_formula_errors_page():
    return _result_page(
        "Formula errors",
        ["Sheet", "Cell", "Error", "Explanation"],
        [
            ["A1", "B1", "#DIV/0!", "Cached formula returns an error."],
            ["A3", "F3", "No cached value", "Recalculate the workbook to update the formula output."],
        ],
    )


def build_formula_differences_page():
    return _result_page(
        "Formula differences",
        ["Sheet", "Cell", "Expected", "Found", "Explanation"],
        [
            ["A1", "B2", "=SUM(A1:A2)", "=A1+A2", "Formula changed."],
            ["A3", "F4", "=A1", "15", "Formula removed."],
            ["Input_O1", "AB21", "1002", "=1002", "Formula added."],
        ],
    )


def build_unexpected_formulas_page():
    return _result_page(
        "Unexpected formulas",
        ["Sheet", "Cell", "Formula found", "Explanation"],
        [["Inputs", "H13", "=SUM(B12:C12)", "A formula was used where a value was expected."]],
    )


def build_workbook_structure_page():
    return _result_page(
        "Workbook structure",
        ["Sheet", "Expected", "Found", "Explanation"],
        [
            ["G1", "5 rows, 6 columns", "7 rows, 1 column", "2 rows were added and 5 columns were removed."],
            ["H2", "No sheet", "Sheet H2", "Unexpected sheet was added."],
            ["J3", "Sheet J3", "No sheet", "Expected sheet was removed."],
        ],
    )


def build_admin_sign_in_page():
    return html.Div(
        [
            build_page_heading(
                "Validation Service administration",
                hint="Set up submissions, validation rules and company templates.",
            ),
            _actions(build_primary_button("Sign in")),
        ]
    )


def build_manage_submissions_page():
    return html.Div(
        [
            build_page_heading("Manage submissions"),
            build_data_table(
                ["Submission ID", "Process name", "Period", "Created", "Status", "Action"],
                [
                    ["aaaa-bbbb-ccc-2135", "Annual Performance Review", "2026 to 2027", "1 December 2026", build_status_tag("Open", status="open"), dcc.Link("Manage", href=f"{FLOW_PREVIEW_PATH}/edit-submission", className="govuk-link")],
                    ["dddd-eeee-ffff-2343", "Quarterly Data", "2025 to 2026 Q2", "3 November 2026", build_status_tag("Closed", status="closed"), dcc.Link("Manage", href=f"{FLOW_PREVIEW_PATH}/edit-submission", className="govuk-link")],
                ],
                caption="Configured submissions",
            ),
            _actions(
                build_primary_button("Add submission"),
                dcc.Link("Test submission", href=f"{FLOW_PREVIEW_PATH}/find-submission-id", className="govuk-link"),
            ),
        ]
    )


def build_add_submission_page(*, populated: bool = False):
    return html.Div(
        [
            build_page_heading("Add new submission", intro="Step 1 of 4"),
            build_text_input("new-process-name", "Process name", value="Annual Performance Review" if populated else None),
            build_text_input("new-submission-period", "Submission period", value="2026 to 2027" if populated else None),
            _actions(
                build_primary_button("Continue"),
                build_back_link("Back", href=f"{FLOW_PREVIEW_PATH}/manage-submissions"),
            ),
        ]
    )


def build_upload_rules_page():
    return html.Div(
        [
            build_page_heading("Add new submission", intro="Step 2 of 4"),
            build_page_section(
                "Upload the rules YAML file",
                [
                    html.P("Upload a .yaml or .yml rules file for this process. The service will check it before you continue.", className="govuk-body"),
                    build_file_upload("Rules YAML file", "new-rules-file", accept=".yaml,.yml"),
                ],
            ),
            _actions(build_primary_button("Continue"), build_back_link("Back", href=f"{FLOW_PREVIEW_PATH}/add-submission")),
        ]
    )


def build_select_checks_page():
    options = [
        {"label": "Formula Difference", "value": "formula-difference"},
        {"label": "Formula Error", "value": "formula-error"},
        {"label": "Shape Difference", "value": "shape-difference"},
        {"label": "Unexpected Formula", "value": "unexpected-formula"},
    ]
    return html.Div(
        [
            build_page_heading("Add new submission", intro="Step 3 of 4"),
            build_checkbox_group("Select validation checks", "new-submission-checks", options, value=[item["value"] for item in options], hint="Select all checks that should run."),
            _actions(build_primary_button("Check rules and continue"), build_back_link("Back", href=f"{FLOW_PREVIEW_PATH}/upload-rules")),
        ]
    )


def build_configure_companies_page(*, configured: bool = False):
    children = []
    if configured:
        children.extend(
            [
                html.H2("Company details", className="govuk-heading-m"),
                build_data_table(
                    ["Company", "Email", "Template"],
                    [
                        ["Anglian Water", "*@anglianwater.co.uk", "AFW_APR.xlsx"],
                        ["Thames Water", "*@thameswater.co.uk", "TMS_APR.xlsx"],
                    ],
                    caption="Companies configured for this submission",
                ),
            ]
        )
    else:
        children.extend(
            [
                html.P("No companies added yet. Add at least one company to continue.", className="govuk-body"),
            ]
        )
    children.extend(
        [
            _actions(
                build_primary_button("Create submission") if configured else build_primary_button("Add company"),
                dcc.Link("Add another company", href=f"{FLOW_PREVIEW_PATH}/add-company", className="govuk-link") if configured else build_back_link("Back", href=f"{FLOW_PREVIEW_PATH}/select-checks"),
            ),
        ]
    )
    return html.Div(
        [
            build_page_heading("Configure companies", intro="Step 4 of 4 · Annual Performance Review for 2026 to 2027, using apr.yaml"),
            build_page_section("Company details", children),
        ]
    )


def build_add_company_page():
    return html.Div(
        [
            build_page_heading("Add a company", intro="Step 4 of 4 · Annual Performance Review for 2026 to 2027, using apr.yaml", hint="Add the company details and upload the Excel workbook template they must use."),
            build_text_input("new-company-name", "Company name", hint="For example, Anglian Water."),
            build_text_input("new-company-email", "Email address or domain", hint="For example, submissions@company.co.uk."),
            build_file_upload("Excel template (.xlsx)", "new-company-template", accept=".xlsx"),
            _actions(
                build_primary_button("Add company"),
                dcc.Link("Back to companies", href=f"{FLOW_PREVIEW_PATH}/configure-companies", className="govuk-link"),
            ),
        ]
    )


def build_submission_created_page():
    return html.Div(
        [
            build_page_heading("Submission created"),
            build_notification_banner("Submission ID", "aaaa-bbbb-ccc-2135", kind="success"),
            build_data_table(
                ["Company", "Email", "Template"],
                [
                    ["Anglian Water", "*@anglianwater.co.uk", "AFW_APR.xlsx"],
                    ["Thames Water", "*@thameswater.co.uk", "TMS_APR.xlsx"],
                ],
                caption="Companies included in the new submission",
            ),
            _actions(dcc.Link("Return to submissions", href=f"{FLOW_PREVIEW_PATH}/manage-submissions", className="govuk-link")),
        ]
    )


def build_edit_submission_page():
    check_options = [
        {"label": "Formula Difference", "value": "formula-difference"},
        {"label": "Formula Error", "value": "formula-error"},
        {"label": "Shape Difference", "value": "shape-difference"},
        {"label": "Unexpected Formula", "value": "unexpected-formula"},
    ]
    return html.Div(
        [
            build_page_heading("Edit submission", intro="dddd-eeee-ffff-2343 · Quarterly Data · 2025 to 2026, Quarter 2", hint="Open allows submissions; Closed stops them."),
            build_select("submission-status", "Status", [{"label": "Open", "value": "open"}, {"label": "Closed", "value": "closed"}], value="open"),
            build_page_section(
                "Validation rules",
                [
                    build_file_upload("Rules YAML file", "edit-rules-file", accept=".yaml,.yml", current_filename="qd.yaml"),
                    build_action_group([build_template_download_link("qd.yaml", href="#qd-yaml")]),
                    build_checkbox_group("Validation checks", "edit-submission-checks", check_options, value=[item["value"] for item in check_options]),
                ],
            ),
            build_page_section(
                "Companies",
                [
                    build_data_table(
                        ["Company", "Email", "Template", "Last login", "Modified", "Action"],
                        [["Anglian Water", "*@anglianwater.co.uk", "AFW_QD.xlsx", "Not recorded", "Not modified", dcc.Link("Edit", href=f"{FLOW_PREVIEW_PATH}/edit-company", className="govuk-link")]],
                        caption="Companies for this submission",
                    ),
                ],
            ),
            _actions(build_primary_button("Save changes"), dcc.Link("Cancel", href=f"{FLOW_PREVIEW_PATH}/manage-submissions", className="govuk-link")),
        ]
    )


def build_edit_company_page():
    return html.Div(
        [
            build_page_heading("Edit company", intro="dddd-eeee-ffff-2343", hint="Quarterly Data for 2025 to 2026, Quarter 2"),
            build_page_section(
                "Company details",
                [
                    build_text_input("edit-company-name", "Company name", value="Anglian Water"),
                    build_text_input("edit-company-email", "Email address", value="*@anglianwater.co.uk"),
                    build_file_upload("Excel template (.xlsx)", "edit-company-template", accept=".xlsx", current_filename="AFW_QD.xlsx"),
                    build_action_group([build_template_download_link("AFW_QD.xlsx", href="#afw-qd-template")]),
                    _actions(build_primary_button("Save changes"), dcc.Link("Cancel", href=f"{FLOW_PREVIEW_PATH}/edit-submission", className="govuk-link")),
                    build_action_group([build_destructive_link("Remove this company", href=f"{FLOW_PREVIEW_PATH}/remove-company")]),
                ],
            ),
        ]
    )


def build_remove_company_page():
    return html.Div(
        [
            build_page_heading("Remove Anglian Water?"),
            html.P("This will remove the company and its template assignment from this submission.", className="govuk-body"),
            build_warning_text("The company will no longer be able to use this submission."),
            _actions(
                build_warning_button("Remove company"),
                dcc.Link("Cancel and return", href=f"{FLOW_PREVIEW_PATH}/edit-company", className="govuk-link"),
            ),
        ]
    )


SCREEN_GROUPS = [
    (
        "Public user flow",
        [
            ("start", "Start page", build_start_page, "public-signed-out"),
            ("help", "Help with the service", build_help_page, "public"),
            ("report-problem", "Report a problem", build_report_problem_page, "public"),
            ("find-submission-id", "Enter submission ID", build_submission_id_page, "public"),
            ("find-submission-id-filled", "Enter submission ID (example value)", lambda: build_submission_id_page(value="aaaa-bbbb-cccc-1234"), "public"),
            ("find-submission-id-error", "Enter submission ID (error)", lambda: build_submission_id_page(value="dddd-eeee-ffff-gggg", error=True), "public"),
            ("submission-found", "Submission found", build_submission_found_page, "public"),
            ("upload-workbook", "Upload workbook", build_upload_workbook_page, "public"),
            ("upload-workbook-error", "Upload workbook (error)", lambda: build_upload_workbook_page(error=True), "public"),
            ("checking-workbook", "Checking workbook", build_checking_page, "public"),
            ("validation-success", "Validation passed", build_validation_success_page, "public"),
            ("validation-failure", "Validation needs changes", build_validation_failure_page, "public"),
            ("results-formula-errors", "Results: formula errors", build_formula_errors_page, "public"),
            ("results-formula-differences", "Results: formula differences", build_formula_differences_page, "public"),
            ("results-unexpected-formulas", "Results: unexpected formulas", build_unexpected_formulas_page, "public"),
            ("results-workbook-structure", "Results: workbook structure", build_workbook_structure_page, "public"),
        ],
    ),
    (
        "Administration flow",
        [
            ("admin-sign-in", "Administration sign-in", build_admin_sign_in_page, "admin-signed-out"),
            ("manage-submissions", "Manage submissions", build_manage_submissions_page, "admin"),
            ("add-submission", "Add submission: process and period", build_add_submission_page, "admin-add"),
            ("add-submission-filled", "Add submission: example values", lambda: build_add_submission_page(populated=True), "admin-add"),
            ("upload-rules", "Add submission: upload rules", build_upload_rules_page, "admin-add"),
            ("select-checks", "Add submission: select checks", build_select_checks_page, "admin-add"),
            ("configure-companies", "Configure companies: empty", build_configure_companies_page, "admin-add"),
            ("add-company", "Add a company", build_add_company_page, "admin-add"),
            ("configure-companies-complete", "Configure companies: ready to create", lambda: build_configure_companies_page(configured=True), "admin-add"),
            ("submission-created", "Submission created", build_submission_created_page, "admin"),
            ("edit-submission", "Manage submission and validation rules", build_edit_submission_page, "admin"),
            ("edit-company", "Edit company", build_edit_company_page, "admin"),
            ("remove-company", "Confirm company removal", build_remove_company_page, "admin"),
        ],
    ),
]


SCREEN_LOOKUP = {
    slug: {"title": title, "builder": builder, "audience": audience}
    for _, screens in SCREEN_GROUPS
    for slug, title, builder, audience in screens
}


def build_mockup_preview_index():
    sections = []
    for group_name, screens in SCREEN_GROUPS:
        sections.append(
            build_page_section(
                group_name,
                [
                    html.Ul(
                        [
                            html.Li(
                                dcc.Link(title, href=f"{FLOW_PREVIEW_PATH}/{slug}", className="govuk-link")
                            )
                            for slug, title, _, _ in screens
                        ],
                        className="govuk-list",
                    )
                ],
            )
        )
    return html.Div(
        [
            build_page_heading(
                "Validation Service page preview",
                intro="Developer preview",
                hint="Open each static screen to check how the shared components work together. Controls are examples only; no data is saved and no validation runs.",
            ),
            *sections,
        ]
    )


def get_mockup_screen(slug: str):
    screen = SCREEN_LOOKUP.get(slug)
    return screen["builder"]() if screen else None


def get_mockup_audience(slug: str) -> str | None:
    screen = SCREEN_LOOKUP.get(slug)
    return screen["audience"] if screen else None


def get_admin_navigation_path(slug: str) -> str:
    if slug in {"add-submission", "add-submission-filled", "upload-rules", "select-checks", "configure-companies", "add-company", "configure-companies-complete"}:
        return f"{FLOW_PREVIEW_PATH}/add-submission"
    return f"{FLOW_PREVIEW_PATH}/manage-submissions"


def build_admin_context():
    return html.P("Ofwat administration", className="govuk-body govuk-width-container")
