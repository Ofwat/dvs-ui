"""Dash adapter translating user events to managed public-flow use cases."""

from __future__ import annotations

from dash import Input, Output, State, dcc, no_update
from dash.exceptions import PreventUpdate
from flask import abort, current_app, request, send_file
from io import BytesIO
from time import time

from application.basic_validation_reports import build_results_ods, build_results_filename
from application.basic_validation_models import BasicValidationResult
from components.validation_service import build_error_summary, validation_progress_timing
from .authorization import can_access_context
from .application import ManagedPublicFlow
from .navigation import is_back_navigation, path_for_context
from .state_machine import FlowContext, FlowState, TransitionEvent, transition
from .views import PUBLIC_FLOW_ENTRY_PATH, PUBLIC_FLOW_NEW_SUBMISSION_PATH, PUBLIC_FLOW_PATH, PUBLIC_FLOW_START_PATH
from services.identity.web import authenticated_action, current_principal
from web.audit_log import record_request_event, upload_diagnostics


def build_public_results_download(result: BasicValidationResult):
    """Build an OpenDocument Spreadsheet download from the typed result."""
    return dcc.send_bytes(
        build_results_ods(result),
        filename=build_results_filename(result.candidate_filename),
        type="application/vnd.oasis.opendocument.spreadsheet",
    )


def _resolve_public_upload(contents, filename, stored_upload):
    """Recover a busy upload from the in-memory adapter store after a page rerender."""
    stored_upload = stored_upload if isinstance(stored_upload, dict) else {}
    if not isinstance(contents, str) or not contents:
        contents = stored_upload.get("contents")
    if not isinstance(filename, str) or not filename:
        filename = stored_upload.get("filename")
    if not isinstance(contents, str) or not isinstance(filename, str):
        return None, None
    return contents, filename


def _record_cancelled_validation(previous: FlowContext, updated: FlowContext) -> None:
    """Audit only a confirmed transition out of validation to the upload screen."""
    if (
        (
            previous.state is FlowState.VALIDATING
            and updated.state is FlowState.UPLOAD_WORKBOOK
        )
        or (
            previous.state is FlowState.VALIDATION_BUSY
            and previous.validation_job_id
            and updated.state is FlowState.VALIDATION_BUSY
            and not updated.validation_job_id
        )
    ):
        record_request_event(
            "validation_cancelled",
            target_id="managed-validation",
            target_type="job",
            status="cancelled",
            correlation_id=previous.validation_job_id,
        )


def register_public_flow_callbacks(app, flow: ManagedPublicFlow, owner_id_provider):
    def require_flow_access(context: FlowContext | None = None):
        principal = current_principal()
        company_access = lambda submission_id, company_id, email: flow.can_access_configured_company(
            owner_id_provider(), submission_id, company_id, email
        )
        if not can_access_context(context, principal, company_access):
            abort(403)
        if context is None:
            return None
        try:
            return flow.refresh_context_submission(
                context,
                owner_id_provider(),
                submitter_email=principal.email,
                administrator=principal.role == "admin",
            )
        except LookupError:
            abort(403)

    def refresh_or_recover_active_validation(context: FlowContext) -> FlowContext | None:
        """Refresh trusted config, or cancel and clear a job whose access was revoked."""
        if (
            context.state not in {FlowState.VALIDATING, FlowState.VALIDATION_BUSY}
            or not context.validation_job_id
        ):
            return None
        principal = current_principal()
        if principal is None:
            abort(401)
        owner_id = owner_id_provider()
        company_access = lambda submission_id, company_id, email: flow.can_access_configured_company(
            owner_id, submission_id, company_id, email
        )
        available = can_access_context(context, principal, company_access)
        if available:
            try:
                refreshed = flow.refresh_context_submission(
                    context,
                    owner_id,
                    submitter_email=principal.email,
                    administrator=principal.role == "admin",
                )
                return refreshed
            except LookupError:
                available = False
        if available:
            return context
        unavailable = flow.recover_unavailable_submission(context, owner_id)
        record_request_event(
            "validation_access_revoked",
            target_id="managed-validation",
            target_type="job",
            status="access_revoked",
            correlation_id=context.validation_job_id,
        )
        return unavailable

    @app.server.get("/submission-files/<submission_id>/template")
    def download_submission_template(submission_id: str):
        principal = current_principal()
        if principal is None:
            abort(401)
        owner_id = owner_id_provider()
        try:
            submitter_email = "" if principal.role == "admin" else principal.email
            filename, contents = flow.get_template(
                owner_id, submission_id, request.args.get("company_id", ""), submitter_email
            )
        except LookupError:
            abort(404)
        except Exception:
            abort(503)
        response = send_file(
            BytesIO(contents),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=filename,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.callback(
        Output("public-flow-context", "data", allow_duplicate=True),
        Output("public-workbook-upload-payload", "data", allow_duplicate=True),
        Input("url", "pathname"),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def navigate_public_flow(pathname, raw_context):
        context = FlowContext.from_dict(raw_context)
        if pathname == PUBLIC_FLOW_NEW_SUBMISSION_PATH:
            return flow.start(context, owner_id_provider()).to_dict(), None
        context = require_flow_access(context)
        if context.admin_test and context.state is FlowState.SUBMISSION_FOUND and is_back_navigation(context, pathname):
            return FlowContext().to_dict(), None
        if pathname == PUBLIC_FLOW_ENTRY_PATH and context.state is FlowState.START:
            return flow.start(context).to_dict(), None
        if pathname == path_for_context(context):
            return no_update, no_update
        if is_back_navigation(context, pathname):
            updated = flow.go_back(context, owner_id_provider())
            _record_cancelled_validation(context, updated)
            return updated.to_dict(), None
        return no_update, None

    @app.callback(
        Output("url", "pathname"),
        Output("public-flow-context", "data"),
        Input("submit-public-submission-id", "n_clicks", allow_optional=True),
        State("submission-id", "value", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def submit_public_submission_id(n_clicks, submission_id, raw_context):
        if not n_clicks:
            raise PreventUpdate
        context = FlowContext.from_dict(raw_context)
        # Every ID submission starts a fresh public journey, clearing stale tab state.
        context = flow.start(context, owner_id_provider())
        context = require_flow_access(context)
        principal = current_principal()
        context = flow.find_submission(
            context, owner_id_provider(), submission_id, submitter_email=principal.email
        )
        if context.state in {FlowState.SUBMISSION_FOUND, FlowState.SUBMISSION_CLOSED}:
            try:
                flow.record_submission_login(context, owner_id_provider(), principal.email)
            except Exception:
                current_app.logger.exception("Could not update configured company last-login timestamp")
        return path_for_context(context), context.to_dict()

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("continue-public-upload", "n_clicks", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def continue_public_upload(n_clicks, raw_context):
        if not n_clicks:
            raise PreventUpdate
        context = FlowContext.from_dict(raw_context)
        context = require_flow_access(context)
        if context.state is not FlowState.SUBMISSION_FOUND:
            return path_for_context(context), context.to_dict()
        context = flow.continue_to_upload(context)
        return path_for_context(context), context.to_dict()

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Output("public-workbook-upload", "contents"),
        Output("public-workbook-upload", "filename"),
        Output("public-workbook-upload-payload", "data"),
        Input("check-public-workbook", "n_clicks", allow_optional=True),
        State("public-workbook-upload", "contents", allow_optional=True),
        State("public-workbook-upload", "filename", allow_optional=True),
        State("public-workbook-upload-label-upload-error", "data", allow_optional=True),
        State("public-flow-context", "data"),
        State("public-workbook-upload-payload", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def check_public_workbook(n_clicks, contents, filename, upload_error, raw_context, stored_upload):
        if not n_clicks:
            raise PreventUpdate
        contents, filename = _resolve_public_upload(contents, filename, stored_upload)
        file_name, file_size, file_hash = upload_diagnostics(contents, filename)
        if upload_error:
            # The shared GOV.UK file-upload behaviour already shows this error and
            # updates the summary. Keep the current upload mounted so that its
            # file selection and client-managed field error remain intact.
            record_request_event(
                "validation_rejected", target_id="check-public-workbook", target_type="button",
                filename=file_name, file_size_bytes=file_size, file_sha256=file_hash,
                status="file_type_error",
            )
            return no_update, no_update, no_update, no_update, None
        context = FlowContext.from_dict(raw_context)
        context = require_flow_access(context)
        if context.state is not FlowState.UPLOAD_WORKBOOK and not (
            context.state is FlowState.VALIDATION_BUSY and not context.validation_job_id
        ):
            return path_for_context(context), context.to_dict(), None, None, None
        context = flow.submit_workbook(
            context,
            owner_id_provider(),
            filename,
            contents,
        )
        if context.state is FlowState.VALIDATING:
            job_id = context.validation_job_id
            record_request_event(
                "validation_started", target_id="public-workbook-upload", target_type="file",
                filename=file_name, file_size_bytes=file_size, file_sha256=file_hash,
                checks_selected=context.submission.selected_checks if context.submission else (),
                status="queued", correlation_id=job_id,
            )
            record_request_event(
                "validation_started", target_id="check-public-workbook", target_type="button",
                checks_selected=context.submission.selected_checks if context.submission else (),
                status="queued", correlation_id=job_id,
            )
        elif context.state is FlowState.SERVICE_ERROR:
            record_request_event(
                "validation_service_error", target_id="check-public-workbook", target_type="button",
                filename=file_name, file_size_bytes=file_size, file_sha256=file_hash,
                status="service_error", correlation_id=context.validation_job_id,
            )
        else:
            record_request_event(
                "validation_rejected", target_id="check-public-workbook", target_type="button",
                filename=file_name, file_size_bytes=file_size, file_sha256=file_hash,
                status=context.state.value, correlation_id=context.validation_job_id,
            )
        clear_upload = context.state is FlowState.VALIDATING or context.state is FlowState.SERVICE_ERROR
        stored_payload = (
            {"contents": contents, "filename": filename}
            if context.validation_busy and contents and filename
            else None
        )
        return (
            path_for_context(context),
            context.to_dict(),
            None if clear_upload else no_update,
            None if clear_upload else no_update,
            stored_payload,
        )

    @app.callback(
        Output("public-workbook-error-summary", "children"),
        Output("public-workbook-error-summary", "hidden"),
        Input("public-workbook-upload-label-upload-error", "data", allow_optional=True),
        prevent_initial_call=True,
    )
    @authenticated_action
    def show_public_upload_error_summary(upload_error):
        if not upload_error:
            return [], True
        summary = build_error_summary(
            "There is a problem",
            [
                {
                    "message": "The Excel workbook (.xlsx) must have a .xlsx extension.",
                    "field_id": "public-workbook-upload-label-input",
                }
            ],
            element_id="public-workbook-error-summary",
        )
        return summary.children, False

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("public-validation-progress-tick", "n_intervals", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def poll_public_workbook(n_intervals, raw_context):
        if not n_intervals:
            raise PreventUpdate
        context = FlowContext.from_dict(raw_context)
        refreshed = refresh_or_recover_active_validation(context)
        if refreshed is None:
            context = require_flow_access(context)
        else:
            context = refreshed
            if context.state is FlowState.ENTER_SUBMISSION_ID:
                return path_for_context(context), context.to_dict()
        updated = flow.poll_validation(context, owner_id_provider())
        if updated == context:
            raise PreventUpdate
        if context.state is FlowState.VALIDATING and updated.state is not FlowState.VALIDATING:
            if updated.state in {FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES}:
                result = flow.get_validation_result(owner_id_provider(), context.validation_job_id)
                if result is not None:
                    counts = {outcome.rule_code: outcome.issue_count for outcome in result.outcomes}
                    record_request_event(
                        "validation_completed", target_id="managed-validation", target_type="job",
                        status=result.status, checks_selected=tuple(counts), error_counts=counts,
                        correlation_id=context.validation_job_id,
                    )
            elif updated.state is FlowState.SERVICE_ERROR:
                record_request_event(
                    "validation_service_error", target_id="managed-validation", target_type="job",
                    status="service_error", correlation_id=context.validation_job_id,
                )
        return path_for_context(updated), updated.to_dict()

    @app.callback(
        Output("public-validation-progress-elapsed", "children"),
        Input("public-validation-progress-tick", "n_intervals", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def update_public_validation_timer(n_intervals, raw_context):
        if not n_intervals:
            raise PreventUpdate
        context = FlowContext.from_dict(raw_context)
        if context.state not in {FlowState.VALIDATING, FlowState.VALIDATION_BUSY} or not context.validation_job_id:
            raise PreventUpdate
        elapsed = (
            max(0, min(int(time()) - context.validation_started_at, 86_400))
            if context.validation_started_at > 0
            else 0
        )
        return validation_progress_timing(
            elapsed,
            context.validation_estimated_seconds or None,
        )

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("cancel-public-validation", "n_clicks", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def cancel_public_workbook(n_clicks, raw_context):
        if not n_clicks:
            raise PreventUpdate
        context = FlowContext.from_dict(raw_context)
        context = require_flow_access(context)
        updated = flow.cancel_validation(context, owner_id_provider())
        if updated == context:
            raise PreventUpdate
        _record_cancelled_validation(context, updated)
        return path_for_context(updated), updated.to_dict()

    @app.callback(
        Output("public-validation-download", "data"),
        Input("public-validation-download-button", "n_clicks", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def download_public_results(n_clicks, raw_context):
        context = FlowContext.from_dict(raw_context)
        context = require_flow_access(context)
        if not n_clicks or not context.validation_job_id:
            raise PreventUpdate
        try:
            result = flow.get_validation_result(owner_id_provider(), context.validation_job_id)
            if result is None:
                raise PreventUpdate
            return build_public_results_download(result)
        except PreventUpdate:
            raise
        except Exception as exc:
            current_app.logger.warning(
                "Managed workbook report could not be generated (%s)", type(exc).__name__
            )
            raise PreventUpdate from None

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("upload-corrected-public-workbook", "n_clicks", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def upload_corrected_public_workbook(n_clicks, raw_context):
        if not n_clicks:
            raise PreventUpdate
        current_context = FlowContext.from_dict(raw_context)
        current_context = require_flow_access(current_context)
        if current_context.state is not FlowState.NEEDS_CHANGES:
            return path_for_context(current_context), current_context.to_dict()
        context = transition(
            current_context,
            TransitionEvent.UPLOAD_CORRECTED_WORKBOOK,
        )
        return path_for_context(context), context.to_dict()

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("reset-public-flow", "n_clicks", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def reset_public_flow(n_clicks, raw_context):
        if not n_clicks:
            raise PreventUpdate
        context = flow.start(FlowContext.from_dict(raw_context), owner_id_provider())
        return path_for_context(context), context.to_dict()
