"""GOV.UK presentation for administrator management; no persistence or policy."""

from dash import dcc, html
from datetime import datetime, timezone
import json
from urllib.parse import parse_qs

from components import (
    build_action_group,
    build_back_link,
    build_checkbox_group,
    build_data_table,
    build_destructive_link,
    build_download_button,
    build_error_summary,
    build_file_upload,
    build_notification_banner,
    build_page_heading,
    build_primary_button,
    build_secondary_button,
    build_select,
    build_text_input,
    build_warning_button,
    build_warning_text,
    build_status_tag,
)

from .application import AVAILABLE_CHECKS
from .models import CompanyConfig, SubmissionConfig, SubmissionDraft
from .application import AdminManagementApplication
from .models import AdminFlowError, AdminNotFound


CHECK_OPTIONS = [
    {"label": "Formula difference", "value": "formula_difference"},
    {"label": "Workbook structure difference", "value": "sheet_structure"},
    {"label": "Formula errors", "value": "formula_error"},
    {"label": "Unexpected formulas", "value": "unexpected_formula"},
]


def _actions(*items):
    return build_action_group(list(items))


def _display_date(value: str | None, fallback: str) -> str:
    if not value:
        return fallback
    try:
        date = datetime.fromisoformat(value)
        return f"{date.day} {date.strftime('%B %Y')}"
    except (ValueError, TypeError):
        return str(value)


def _display_timestamp(value: str | None, fallback: str) -> str:
    if not value:
        return fallback
    try:
        timestamp = datetime.fromisoformat(value)
        timestamp = timestamp.replace(tzinfo=timezone.utc) if timestamp.tzinfo is None else timestamp.astimezone(timezone.utc)
        return f"{timestamp.day} {timestamp.strftime('%B %Y at %H:%M')} UTC"
    except (ValueError, TypeError):
        return str(value)


def _errors(errors: dict[str, str] | None, field_ids: dict[str, str] | None = None):
    errors = errors or {}
    if not errors:
        return []
    ids = {
        "process_name": "admin-process-name",
        "period": "admin-period",
        "rules": "admin-rules-upload-label-input",
        "checks": "admin-checks",
        "company_name": "admin-company-name",
        "email_pattern": "admin-email-pattern",
        "template": "admin-template-upload-label-input",
        "company": "admin-test-company",
        "configuration": "admin-add-company-link",
    }
    ids.update(field_ids or {})
    return build_error_summary(
        "There is a problem",
        [{"message": message, "field_id": ids.get(key, "admin-process-name")} for key, message in errors.items()],
        element_id="admin-error-summary",
    )


def submission_list_page(submissions: tuple[SubmissionConfig, ...], feedback: str = ""):
    rows = []
    for item in submissions:
        rows.append([
            item.submission_id,
            item.process_name,
            item.period,
            _display_date(item.created_at, "Not recorded"),
            build_status_tag("Open", status="open") if item.status == "open" else build_status_tag("Closed", status="closed"),
            dcc.Link("Manage", href=f"/admin/submissions/{item.submission_id}", className="govuk-link"),
            dcc.Link("Test submission", href=f"/admin/submissions/{item.submission_id}/test", className="govuk-link"),
        ])
    content = [build_page_heading("Manage submissions", hint="Create and manage validation rules, company access and templates.")]
    if feedback:
        content.append(build_notification_banner("Submission updated", feedback, kind="success"))
    if rows:
        content.append(build_data_table(["Submission ID", "Process", "Period", "Created", "Status", "Manage", "Test"], rows, caption="Configured submissions"))
    else:
        content.append(html.P("There are no configured submissions yet.", className="govuk-body"))
    content.append(_actions(build_primary_button("Add submission", element_id="admin-start-submission")))
    return html.Div(content)


def submission_created_page(submission: SubmissionConfig):
    company_rows = [[company.name, company.email_pattern, company.template_filename] for company in submission.companies]
    return html.Div([
        build_page_heading("Submission created"),
        build_notification_banner("Submission created", f"Submission ID: {submission.submission_id}", kind="success"),
        build_data_table(["Company", "Email or domain", "Template"], company_rows, caption="Companies configured for this submission"),
        _actions(
            dcc.Link("Manage this submission", href=f"/admin/submissions/{submission.submission_id}", className="govuk-link"),
            dcc.Link("Return to submissions", href="/admin/submissions", className="govuk-link"),
        ),
    ])


def details_page(draft: SubmissionDraft, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back", href="/admin/submissions"),
        build_page_heading("Add new submission", intro="Step 1 of 4"),
        _errors(errors),
        build_text_input("admin-process-name", "Process name", value=draft.process_name, error=(errors or {}).get("process_name"), required=True),
        build_text_input("admin-period", "Submission period", value=draft.period, error=(errors or {}).get("period"), required=True),
        dcc.Store(id="admin-draft-version", data=draft.version),
        _actions(build_primary_button("Continue", element_id="admin-save-details"), build_secondary_button("Cancel setup", element_id="admin-cancel-draft")),
    ])


def rules_page(draft: SubmissionDraft, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back", href=f"/admin/submissions/new/{draft.draft_id}/details"),
        build_page_heading("Add new submission", intro="Step 2 of 4"),
        _errors(errors, {"rules": "admin-rules-upload-label-input"}),
        html.P("The four standard validation checks are selected by default. You can upload a custom YAML file to store with this submission.", className="govuk-body"),
        html.P("The uploaded YAML file is available to administrators to download. It does not currently change which validation checks run.", className="govuk-body"),
        build_file_upload("Custom YAML file (.yaml or .yml) (optional)", "admin-rules-upload", accept=".yaml,.yml", current_filename=draft.rules_filename or None, hint="Leave this empty to use the four standard checks."),
        dcc.Store(id="admin-draft-version", data=draft.version),
        _actions(build_primary_button("Continue", element_id="admin-save-rules"), build_secondary_button("Cancel setup", element_id="admin-cancel-draft")),
    ])


def checks_page(draft: SubmissionDraft, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back", href=f"/admin/submissions/new/{draft.draft_id}/rules"),
        build_page_heading("Add new submission", intro="Step 3 of 4"),
        _errors(errors, {"checks": "admin-checks"}),
        build_checkbox_group("Validation checks", "admin-checks", CHECK_OPTIONS, value=list(draft.selected_checks or AVAILABLE_CHECKS), hint="Choose the checks to run for each workbook."),
        dcc.Store(id="admin-draft-version", data=draft.version),
        _actions(build_primary_button("Continue", element_id="admin-save-checks"), build_secondary_button("Cancel setup", element_id="admin-cancel-draft")),
    ])


def companies_page(draft: SubmissionDraft, errors: dict[str, str] | None = None):
    rows = [[company.name, company.email_pattern, company.template_filename] for company in draft.companies]
    return html.Div([
        build_back_link("Back", href=f"/admin/submissions/new/{draft.draft_id}/checks"),
        build_page_heading("Configure companies", intro="Step 4 of 4"),
        _errors(errors, {"configuration": "admin-add-company-link"}),
        html.P("Add each company that can use this submission. Each company has its own email pattern and workbook template.", className="govuk-body"),
        build_data_table(["Company", "Email or domain", "Template"], rows, caption="Companies configured for this submission") if rows else html.P("Add at least one company before creating the submission.", className="govuk-body"),
        dcc.Store(id="admin-draft-version", data=draft.version),
        _actions(
            dcc.Link("Add a company", href=f"/admin/submissions/new/{draft.draft_id}/company", className="govuk-link", id="admin-add-company-link"),
            *( [build_primary_button("Create submission", element_id="admin-create-submission")] if draft.companies else [] ),
            build_secondary_button("Cancel setup", element_id="admin-cancel-draft"),
        ),
    ])


def add_company_page(draft: SubmissionDraft, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back to companies", href=f"/admin/submissions/new/{draft.draft_id}/companies"),
        build_page_heading("Add a company"),
        _errors(errors, {"company_name": "admin-company-name", "email_pattern": "admin-email-pattern", "template": "admin-template-upload-label-input"}),
        build_text_input("admin-company-name", "Company name", error=(errors or {}).get("company_name"), required=True),
        build_text_input("admin-email-pattern", "Email address or domain", hint="Use the email address or domain pattern that identifies users from this company.", error=(errors or {}).get("email_pattern"), required=True),
        build_file_upload("Excel template (.xlsx)", "admin-template-upload", accept=".xlsx", error=(errors or {}).get("template")),
        dcc.Store(id="admin-draft-version", data=draft.version),
        _actions(build_primary_button("Add company", element_id="admin-save-company"), build_secondary_button("Cancel setup", element_id="admin-cancel-draft")),
    ])


def add_existing_company_page(submission: SubmissionConfig, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back to submission", href=f"/admin/submissions/{submission.submission_id}"),
        build_page_heading("Add a company", intro=f"{submission.process_name} · {submission.period}"),
        _errors(errors, {"company_name": "admin-existing-company-name", "email_pattern": "admin-existing-email-pattern", "template": "admin-existing-template-upload-label-input"}),
        build_text_input("admin-existing-company-name", "Company name", error=(errors or {}).get("company_name"), required=True),
        build_text_input("admin-existing-email-pattern", "Email address or domain", hint="Use the email address or domain pattern that identifies users from this company.", error=(errors or {}).get("email_pattern"), required=True),
        build_file_upload("Excel template (.xlsx)", "admin-existing-template-upload", accept=".xlsx", error=(errors or {}).get("template")),
        dcc.Store(id="admin-submission-version", data=submission.version),
        _actions(build_primary_button("Add company", element_id="admin-add-existing-company")),
    ])


def edit_submission_page(submission: SubmissionConfig, feedback: str = "", errors: dict[str, str] | None = None):
    company_rows = [[
        item.name, item.email_pattern, item.template_filename,
        _display_timestamp(item.last_login, "Not recorded"),
        _display_timestamp(item.modified_at, "Not modified"),
        dcc.Link("Edit", href=f"/admin/submissions/{submission.submission_id}/companies/{item.company_id}", className="govuk-link"),
    ] for item in submission.companies]
    children = [
        build_back_link("Back to submissions", href="/admin/submissions"),
        build_page_heading("Manage submission", intro=f"{submission.process_name} · {submission.period}"),
    ]
    if feedback:
        children.append(build_notification_banner("Changes saved", feedback, kind="success"))
    children.extend([
        _errors(errors, {"process_name": "admin-edit-process-name", "period": "admin-edit-period", "rules": "admin-edit-rules-upload-label-input", "checks": "admin-edit-checks", "status": "admin-status"}),
        build_text_input("admin-edit-process-name", "Process name", value=submission.process_name, error=(errors or {}).get("process_name"), required=True),
        build_text_input("admin-edit-period", "Submission period", value=submission.period, error=(errors or {}).get("period"), required=True),
        build_select("admin-status", "Status", [{"label": "Open", "value": "open"}, {"label": "Closed", "value": "closed"}], value=submission.status, hint="Open allows submissions. Closed prevents new submissions.", store_id="admin-status-store"),
        html.H2("Validation rules", className="govuk-heading-m"),
        html.P(f"Current custom YAML file: {submission.rules_filename}" if submission.rules_filename else "No custom YAML file uploaded.", className="govuk-body"),
        *( [build_download_button("Download configured YAML file", f"/admin/submissions/{submission.submission_id}/rules/download", filename=submission.rules_filename, secondary=True)] if submission.rules_filename else [] ),
        build_file_upload("Upload custom YAML file (.yaml or .yml)" if not submission.rules_filename else "Replace custom YAML file", "admin-edit-rules-upload", accept=".yaml,.yml", current_filename=submission.rules_filename or None),
        build_checkbox_group("Validation checks", "admin-edit-checks", CHECK_OPTIONS, value=list(submission.selected_checks)),
        html.H2("Companies", className="govuk-heading-m"),
        build_data_table(["Company", "Email or domain", "Template", "Last login", "Modified", "Action"], company_rows, caption="Companies for this submission"),
        dcc.Link("Add another company", href=f"/admin/submissions/{submission.submission_id}/companies/add", className="govuk-link"),
        dcc.Store(id="admin-submission-version", data=submission.version),
        _actions(build_primary_button("Save changes", element_id="admin-update-submission"), dcc.Link("Test submission", href=f"/admin/submissions/{submission.submission_id}/test", className="govuk-link")),
        html.P(build_destructive_link("Remove this submission", href=f"/admin/submissions/{submission.submission_id}/remove"), className="govuk-body"),
    ])
    return html.Div(children)


def remove_submission_page(submission: SubmissionConfig, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back to submission", href=f"/admin/submissions/{submission.submission_id}"),
        build_page_heading(f"Remove {submission.process_name} submission?"),
        _errors(errors, {"configuration": "admin-confirm-remove-submission"}),
        html.P("This permanently removes the submission, its validation rules and all configured companies and templates.", className="govuk-body"),
        dcc.Store(id="admin-submission-version", data=submission.version),
        _actions(build_warning_button("Remove submission", element_id="admin-confirm-remove-submission"), dcc.Link("Cancel", href=f"/admin/submissions/{submission.submission_id}", className="govuk-link")),
    ])


def edit_company_page(submission: SubmissionConfig, company: CompanyConfig, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back to submission", href=f"/admin/submissions/{submission.submission_id}"),
        build_page_heading("Edit company", intro=f"{submission.process_name} · {submission.period}"),
        _errors(errors, {"company_name": "admin-edit-company-name", "email_pattern": "admin-edit-email-pattern", "template": "admin-edit-template-upload-label-input"}),
        build_text_input("admin-edit-company-name", "Company name", value=company.name, error=(errors or {}).get("company_name"), required=True),
        build_text_input("admin-edit-email-pattern", "Email address or domain", value=company.email_pattern, error=(errors or {}).get("email_pattern"), required=True),
        build_download_button("Download configured template", f"/admin/submissions/{submission.submission_id}/companies/{company.company_id}/template/download", filename=company.template_filename, secondary=True),
        build_file_upload("Replace Excel template (.xlsx)", "admin-edit-template-upload", accept=".xlsx", current_filename=company.template_filename, error=(errors or {}).get("template")),
        dcc.Store(id="admin-submission-version", data=submission.version),
        _actions(build_primary_button("Save changes", element_id="admin-update-company")),
        html.P(build_destructive_link("Remove this company", href=f"/admin/submissions/{submission.submission_id}/companies/{company.company_id}/remove"), className="govuk-body"),
    ])


def remove_company_page(submission: SubmissionConfig, company: CompanyConfig, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back to company", href=f"/admin/submissions/{submission.submission_id}/companies/{company.company_id}"),
        build_page_heading(f"Remove {company.name}?"),
        _errors(errors, {"company_name": "admin-confirm-remove-company"}),
        html.P("The company will no longer be able to use this submission.", className="govuk-body"),
        dcc.Store(id="admin-submission-version", data=submission.version),
        _actions(build_warning_button("Remove company", element_id="admin-confirm-remove-company"), dcc.Link("Cancel", href=f"/admin/submissions/{submission.submission_id}/companies/{company.company_id}", className="govuk-link")),
    ])


def test_submission_page(submission: SubmissionConfig, errors: dict[str, str] | None = None):
    return html.Div([
        build_back_link("Back to submission", href=f"/admin/submissions/{submission.submission_id}"),
        build_page_heading("Test submission", hint="Choose the company to submit as. The selected company's template will be used for this test."),
        _errors(errors, {"company": "admin-test-company"}),
        build_select("admin-test-company", "Company", [{"label": company.name, "value": company.company_id} for company in submission.companies], value=submission.companies[0].company_id if submission.companies else None, store_id="admin-test-company-store"),
        build_primary_button("Continue to test submission", element_id="admin-start-test-submission"),
    ])


def render_admin_page(application: AdminManagementApplication, actor, pathname: str, search: str = ""):
    """Resolve an admin route to a view model through the admin application API."""
    path_only, embedded_search = (pathname or "").split("?", 1) if "?" in (pathname or "") else (pathname or "", "")
    search = search or embedded_search
    parts = [part for part in path_only.strip("/").split("/") if part]
    query = parse_qs((search or "").lstrip("?"))
    errors = {}
    if query.get("admin_errors"):
        try:
            parsed_errors = json.loads(query["admin_errors"][0])
            if isinstance(parsed_errors, dict):
                errors = {
                    str(key): str(message)
                    for key, message in parsed_errors.items()
                    if isinstance(key, str) and isinstance(message, str)
                }
        except (TypeError, ValueError):
            errors = {}
    if not errors and query.get("admin_error"):
        errors[query.get("admin_field", ["configuration"])[0]] = query["admin_error"][0]
    notice = query.get("admin_notice", [""])[0]
    try:
        if parts == ["admin", "submissions"]:
            return submission_list_page(application.list_submissions(actor), notice)
        if len(parts) == 5 and parts[:3] == ["admin", "submissions", "new"]:
            draft = application.get_draft(actor, parts[3])
            page = parts[4]
            if page == "details":
                return details_page(draft, errors)
            if page == "rules":
                return rules_page(draft, errors)
            if page == "checks":
                return checks_page(draft, errors)
            if page == "companies":
                return companies_page(draft, errors)
            if page == "company":
                return add_company_page(draft, errors)
        if len(parts) == 4 and parts[:2] == ["admin", "submissions"] and parts[3] == "test":
            submission = application.get_submission(actor, parts[2])
            return test_submission_page(submission, errors)
        if len(parts) == 4 and parts[:2] == ["admin", "submissions"] and parts[3] == "created":
            return submission_created_page(application.get_submission(actor, parts[2]))
        if len(parts) == 4 and parts[:2] == ["admin", "submissions"] and parts[3] == "remove":
            return remove_submission_page(application.get_submission(actor, parts[2]), errors)
        if len(parts) == 5 and parts[:2] == ["admin", "submissions"] and parts[3:] == ["companies", "add"]:
            return add_existing_company_page(application.get_submission(actor, parts[2]), errors)
        if len(parts) in {5, 6} and parts[:2] == ["admin", "submissions"] and parts[3] == "companies":
            submission = application.get_submission(actor, parts[2])
            company = next((item for item in submission.companies if item.company_id == parts[4]), None)
            if company is None:
                raise AdminNotFound("The company could not be found.")
            if len(parts) == 6 and parts[5] == "remove":
                return remove_company_page(submission, company, errors)
            if len(parts) == 5:
                return edit_company_page(submission, company, errors)
        if len(parts) == 3 and parts[:2] == ["admin", "submissions"]:
            return edit_submission_page(application.get_submission(actor, parts[2]), notice, errors)
    except AdminFlowError:
        pass
    return html.Div([
        build_page_heading("Page not found"),
        html.P("This administration page is not available.", className="govuk-body"),
        dcc.Link("Manage submissions", href="/admin/submissions", className="govuk-link"),
    ])



