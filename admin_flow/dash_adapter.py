"""Dash event adapter for administrator commands; use cases own policy and storage."""

from __future__ import annotations

import base64
import json
from io import BytesIO
from urllib.parse import urlencode
from uuid import uuid4

from dash import Input, Output, State, no_update
from dash.exceptions import PreventUpdate
from flask import abort, current_app, send_file
from components.choices import register_choice_group_sync_callbacks
from components.validation_service import build_error_summary

from services.identity.web import current_principal
from web.audit_log import record_request_event, upload_diagnostics
from public_flow.application import ManagedPublicFlow

from .application import AdminManagementApplication
from .models import AdminFlowError, AdminValidationError
from .state_machine import AdminEvent, AdminState, transition


def _decode_upload(value: str | None, max_bytes: int = 100 * 1024 * 1024, field: str = "template") -> bytes:
    if not isinstance(value, str) or not value or "," not in value:
        return b""
    encoded = value.split(",", 1)[1]
    if len(encoded) > ((max_bytes + 2) // 3) * 4:
        raise AdminValidationError({field: f"The uploaded file must be {max_bytes // (1024 * 1024)} MB or smaller."})
    try:
        contents = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        return b""
    if len(contents) > max_bytes:
        raise AdminValidationError({field: f"The uploaded file must be {max_bytes // (1024 * 1024)} MB or smaller."})
    return contents


def _record_admin_change(action: str, resource_type: str, resource_id: str, contents=None, filename=None):
    name, size, digest = upload_diagnostics(contents, filename)
    record_request_event(
        "admin_change", target_id=action, target_type=resource_type,
        filename=name, file_size_bytes=size, file_sha256=digest,
        status="completed", correlation_id=resource_id,
    )


def _failure_path(path: str, field: str | dict[str, str], message: str | None = None) -> str:
    errors = field if isinstance(field, dict) else {field: message or "Check this field and try again."}
    return f"{path}?{urlencode({'admin_errors': json.dumps(errors, ensure_ascii=False)})}"


def _route_part(path: str | None) -> str:
    return (path or "").split("?", 1)[0].rstrip("/")


def _expected_version(value) -> int:
    if isinstance(value, bool):
        raise AdminValidationError({"configuration": "This page is out of date. Reload it before saving."})
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.isdecimal():
        try:
            version = int(value)
        except ValueError:
            version = 0
        if version > 0:
            return version
    raise AdminValidationError({"configuration": "This page is out of date. Reload it before saving."})


def _state_for_route(path: str | None) -> AdminState:
    parts = [part for part in _route_part(path).strip("/").split("/") if part]
    if parts == ["admin", "submissions"]:
        return AdminState.SUBMISSION_LIST
    if len(parts) == 5 and parts[:3] == ["admin", "submissions", "new"]:
        state = {
            "details": AdminState.CREATE_DETAILS,
            "rules": AdminState.CONFIGURE_VALIDATION,
            "checks": AdminState.CONFIGURE_VALIDATION,
            "companies": AdminState.CONFIGURE_COMPANIES,
            "company": AdminState.ADD_COMPANY,
        }.get(parts[4])
        if state is not None:
            return state
    if len(parts) == 5 and parts[3:] == ["companies", "add"]:
        return AdminState.ADD_EXISTING_COMPANY
    if len(parts) == 4 and parts[3] == "test":
        return AdminState.TEST_SUBMISSION
    if len(parts) == 4 and parts[3] == "remove":
        return AdminState.CONFIRM_REMOVE_SUBMISSION
    if len(parts) == 6 and parts[3] == "companies" and parts[5] == "remove":
        return AdminState.CONFIRM_REMOVE_COMPANY
    if len(parts) == 5 and parts[3] == "companies":
        return AdminState.EDIT_COMPANY
    if len(parts) == 3 and parts[:2] == ["admin", "submissions"]:
        return AdminState.EDIT_SUBMISSION
    raise PreventUpdate


def _require_transition(path: str | None, event: AdminEvent) -> AdminState:
    state = _state_for_route(path)
    transition(state, event)
    return state


def register_admin_callbacks(app, administration: AdminManagementApplication, public_flow: ManagedPublicFlow):
    register_choice_group_sync_callbacks(app, ["admin-checks", "admin-edit-checks"])

    @app.server.get("/admin/submissions/<submission_id>/rules/download")
    def download_admin_rules(submission_id: str):
        principal = current_principal()
        if principal is None:
            abort(401)
        if principal.role != "admin":
            abort(403)
        try:
            filename, contents = administration.get_rules_file(principal, submission_id)
        except AdminFlowError:
            abort(404)
        response = send_file(BytesIO(contents), mimetype="application/yaml", as_attachment=True, download_name=filename)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.server.get("/admin/submissions/<submission_id>/companies/<company_id>/template/download")
    def download_admin_template(submission_id: str, company_id: str):
        principal = current_principal()
        if principal is None:
            abort(401)
        if principal.role != "admin":
            abort(403)
        try:
            filename, contents = administration.get_template(principal, submission_id, company_id)
        except AdminFlowError:
            abort(404)
        response = send_file(BytesIO(contents), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", as_attachment=True, download_name=filename)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-start-submission", "n_clicks", allow_optional=True),
        prevent_initial_call=True,
    )
    def start_admin_draft(clicks):
        if not clicks:
            raise PreventUpdate
        _require_transition("/admin/submissions", AdminEvent.ADD_SUBMISSION)
        try:
            draft = administration.start_draft(current_principal())
        except AdminFlowError as exc:
            return _failure_path("/admin/submissions", "configuration", str(exc))
        _record_admin_change("draft.started", "draft", draft.draft_id)
        return f"/admin/submissions/new/{draft.draft_id}/details"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-cancel-draft", "n_clicks", allow_optional=True),
        State("url", "pathname"),
        prevent_initial_call=True,
    )
    def cancel_admin_draft(clicks, path):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.CANCEL_DRAFT)
        parts = route.split("/")
        draft_id = parts[4] if len(parts) > 4 and parts[3] == "new" else ""
        if not draft_id:
            return "/admin/submissions"
        try:
            administration.discard_draft(current_principal(), draft_id)
        except AdminFlowError:
            pass
        return "/admin/submissions"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-save-details", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-draft-version", "data", allow_optional=True),
        State("admin-process-name", "value", allow_optional=True), State("admin-period", "value", allow_optional=True),
        prevent_initial_call=True,
    )
    def save_admin_details(clicks, path, version, process_name, period):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.DETAILS_SAVED)
        draft_id = route.split("/")[4] if len(route.split("/")) > 4 else ""
        try:
            administration.save_details(current_principal(), draft_id, _expected_version(version), process_name, period)
        except AdminValidationError as exc:
            return _failure_path(route, exc.errors)
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("draft.details_saved", "draft", draft_id)
        return f"/admin/submissions/new/{draft_id}/rules"

    @app.callback(
        Output("admin-checks-yaml", "data"),
        Output("admin-rules-preview-feedback", "children"),
        Input("admin-rules-upload", "contents", allow_optional=True),
        State("admin-rules-upload", "filename", allow_optional=True),
        prevent_initial_call=True,
    )
    def preview_admin_rules(contents, filename):
        if not contents:
            raise PreventUpdate
        try:
            checks = administration.preview_validation_checks(
                current_principal(), filename, _decode_upload(contents, 10 * 1024 * 1024, "rules")
            )
        except AdminValidationError as exc:
            return no_update, build_error_summary(
                "There is a problem",
                [{"message": exc.errors.get("rules", "Check the YAML file and try again."), "field_id": "admin-rules-upload-label-input"}],
            )
        except AdminFlowError as exc:
            return no_update, build_error_summary(
                "There is a problem",
                [{"message": str(exc), "field_id": "admin-rules-upload-label-input"}],
            )
        return {"values": list(checks), "revision": uuid4().hex}, []

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-save-validation-configuration", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-draft-version", "data", allow_optional=True),
        State("admin-rules-upload", "contents", allow_optional=True), State("admin-rules-upload", "filename", allow_optional=True),
        State("admin-checks", "data", allow_optional=True),
        prevent_initial_call=True,
    )
    def save_admin_validation_configuration(clicks, path, version, contents, filename, checks):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.VALIDATION_CONFIGURED)
        draft_id = route.split("/")[4] if len(route.split("/")) > 4 else ""
        try:
            rules_contents = _decode_upload(contents, 10 * 1024 * 1024, "rules") if contents is not None else None
            administration.configure_draft_validation(
                current_principal(), draft_id, _expected_version(version), checks,
                filename if contents is not None else None, rules_contents,
            )
        except AdminValidationError as exc:
            return _failure_path(route, exc.errors)
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("draft.validation_configured", "draft", draft_id, contents, filename)
        return f"/admin/submissions/new/{draft_id}/companies"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-save-company", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-draft-version", "data", allow_optional=True),
        State("admin-company-name", "value", allow_optional=True), State("admin-email-pattern", "value", allow_optional=True),
        State("admin-template-upload", "contents", allow_optional=True), State("admin-template-upload", "filename", allow_optional=True),
        prevent_initial_call=True,
    )
    def add_admin_company(clicks, path, version, name, email_pattern, contents, filename):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.COMPANY_SAVED)
        draft_id = route.split("/")[4] if len(route.split("/")) > 4 else ""
        try:
            administration.add_company(current_principal(), draft_id, _expected_version(version), name, email_pattern, filename or "", _decode_upload(contents))
        except AdminValidationError as exc:
            return _failure_path(route, exc.errors)
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("draft.company_added", "draft", draft_id, contents, filename)
        return f"/admin/submissions/new/{draft_id}/companies"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-add-existing-company", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-submission-version", "data", allow_optional=True),
        State("admin-existing-company-name", "value", allow_optional=True), State("admin-existing-email-pattern", "value", allow_optional=True),
        State("admin-existing-template-upload", "contents", allow_optional=True), State("admin-existing-template-upload", "filename", allow_optional=True),
        prevent_initial_call=True,
    )
    def add_existing_admin_company(clicks, path, version, name, email_pattern, contents, filename):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.EXISTING_COMPANY_SAVED)
        parts = route.split("/")
        submission_id = parts[3] if len(parts) > 3 else ""
        try:
            administration.add_submission_company(current_principal(), submission_id, _expected_version(version), name, email_pattern, filename or "", _decode_upload(contents))
        except AdminValidationError as exc:
            return _failure_path(route, exc.errors)
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("submission.company_added", "submission", submission_id, contents, filename)
        return f"/admin/submissions/{submission_id}?admin_notice=Company+added"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-create-submission", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-draft-version", "data", allow_optional=True),
        prevent_initial_call=True,
    )
    def create_admin_submission(clicks, path, version):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.CREATE_SUBMISSION)
        draft_id = route.split("/")[4] if len(route.split("/")) > 4 else ""
        try:
            submission = administration.create_submission(current_principal(), draft_id, _expected_version(version), draft_id)
        except AdminValidationError as exc:
            return _failure_path(route, exc.errors)
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("submission.created", "submission", submission.submission_id)
        return f"/admin/submissions/{submission.submission_id}/created"

    @app.callback(
        Output("admin-edit-checks-yaml", "data"),
        Output("admin-edit-rules-preview-feedback", "children"),
        Input("admin-edit-rules-upload", "contents", allow_optional=True),
        State("admin-edit-rules-upload", "filename", allow_optional=True),
        prevent_initial_call=True,
    )
    def preview_admin_submission_rules(contents, filename):
        if not contents:
            raise PreventUpdate
        try:
            checks = administration.preview_validation_checks(
                current_principal(), filename, _decode_upload(contents, 10 * 1024 * 1024, "rules")
            )
        except AdminValidationError as exc:
            return no_update, build_error_summary(
                "There is a problem",
                [{"message": exc.errors.get("rules", "Check the YAML file and try again."), "field_id": "admin-edit-rules-upload-label-input"}],
            )
        except AdminFlowError as exc:
            return no_update, build_error_summary(
                "There is a problem",
                [{"message": str(exc), "field_id": "admin-edit-rules-upload-label-input"}],
            )
        return {"values": list(checks), "revision": uuid4().hex}, []

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-update-submission", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-submission-version", "data", allow_optional=True),
        State("admin-status-store", "data", allow_optional=True), State("admin-edit-checks", "data", allow_optional=True),
        State("admin-edit-process-name", "value", allow_optional=True), State("admin-edit-period", "value", allow_optional=True),
        State("admin-edit-rules-upload", "contents", allow_optional=True), State("admin-edit-rules-upload", "filename", allow_optional=True),
        prevent_initial_call=True,
    )
    def update_admin_submission(clicks, path, version, status, checks, process_name, period, rules_contents, rules_filename):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.SAVE_SUBMISSION)
        submission_id = route.split("/")[3] if len(route.split("/")) > 3 else ""
        try:
            administration.update_submission(current_principal(), submission_id, _expected_version(version), status or "", checks, rules_filename, _decode_upload(rules_contents, 10 * 1024 * 1024, "rules") if rules_contents is not None else None, process_name, period)
        except AdminValidationError as exc:
            return _failure_path(route, exc.errors)
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("submission.updated", "submission", submission_id, rules_contents, rules_filename)
        return f"{route}?admin_notice=Changes+saved"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-update-company", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-submission-version", "data", allow_optional=True),
        State("admin-edit-company-name", "value", allow_optional=True), State("admin-edit-email-pattern", "value", allow_optional=True),
        State("admin-edit-template-upload", "contents", allow_optional=True), State("admin-edit-template-upload", "filename", allow_optional=True),
        prevent_initial_call=True,
    )
    def update_admin_company(clicks, path, version, name, email_pattern, contents, filename):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.COMPANY_SAVED)
        parts = route.split("/")
        submission_id, company_id = (parts[3], parts[5]) if len(parts) > 5 else ("", "")
        try:
            administration.update_company(current_principal(), submission_id, company_id, _expected_version(version), name, email_pattern, filename, _decode_upload(contents) if contents is not None else None)
        except AdminValidationError as exc:
            return _failure_path(route, exc.errors)
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("submission.company_updated", "submission", submission_id, contents, filename)
        return f"/admin/submissions/{submission_id}?admin_notice=Company+updated"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-confirm-remove-company", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-submission-version", "data", allow_optional=True),
        prevent_initial_call=True,
    )
    def remove_admin_company(clicks, path, version):
        if not clicks:
            raise PreventUpdate
        _require_transition(path, AdminEvent.CONFIRM_REMOVAL)
        parts = _route_part(path).split("/")
        submission_id, company_id = (parts[3], parts[5]) if len(parts) > 5 else ("", "")
        try:
            administration.remove_company(current_principal(), submission_id, company_id, _expected_version(version))
        except AdminValidationError as exc:
            return _failure_path(_route_part(path), exc.errors)
        except AdminFlowError as exc:
            return _failure_path(_route_part(path), "configuration", str(exc))
        _record_admin_change("submission.company_removed", "submission", submission_id)
        return f"/admin/submissions/{submission_id}?admin_notice=Company+removed"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Input("admin-confirm-remove-submission", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-submission-version", "data", allow_optional=True),
        prevent_initial_call=True,
    )
    def remove_admin_submission(clicks, path, version):
        if not clicks:
            raise PreventUpdate
        route = _route_part(path)
        _require_transition(route, AdminEvent.CONFIRM_SUBMISSION_REMOVAL)
        parts = route.split("/")
        submission_id = parts[3] if len(parts) > 3 else ""
        try:
            administration.remove_submission(current_principal(), submission_id, _expected_version(version))
        except AdminFlowError as exc:
            return _failure_path(route, "configuration", str(exc))
        _record_admin_change("submission.removed", "submission", submission_id)
        return "/admin/submissions?admin_notice=Submission+removed"

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("admin-start-test-submission", "n_clicks", allow_optional=True),
        State("url", "pathname"), State("admin-test-company-store", "data", allow_optional=True),
        prevent_initial_call=True,
    )
    def start_admin_test(clicks, path, company_id):
        if not clicks:
            raise PreventUpdate
        _require_transition("/admin/submissions", AdminEvent.TEST)
        parts = _route_part(path).split("/")
        submission_id = parts[3] if len(parts) > 3 else ""
        try:
            config = administration.get_submission(current_principal(), submission_id)
            if not any(item.company_id == company_id for item in config.companies):
                raise LookupError("Company not found")
            context = public_flow.start_admin_test(current_principal().subject, submission_id, company_id)
        except (AdminFlowError, StopIteration) as exc:
            current_app.logger.exception("Admin test submission could not resolve the selected company")
            return _failure_path(_route_part(path), "company", "Choose a company configured for this submission."), no_update
        except LookupError:
            current_app.logger.warning("Admin test submission selected an unknown company id")
            return _failure_path(_route_part(path), "company", "Choose a company configured for this submission."), no_update
        _record_admin_change("submission.test_started", "submission", submission_id)
        return "/public-flow/submission-found", context.to_dict()
