"""Dash web adapter for the basic validation application API."""

from __future__ import annotations

from functools import wraps

from dash import Input, Output, State, dcc, no_update
from dash.exceptions import PreventUpdate
from flask import current_app

from application.basic_validation import BasicValidationApplication
from application.basic_validation_reports import build_results_csv, build_results_filename
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationResult,
    BasicValidationRequest,
)
from components.validation_service import (
    build_error_summary,
    build_feedback_message,
    build_progress_cancel_action,
    build_validation_results,
)
from pages.basic_validation import CHECK_OPTIONS, build_basic_validation_form
from services.identity.web import current_principal


def require_local_authenticated_user(callback):
    """Limit the standalone utility to an authenticated local developer session."""
    @wraps(callback)
    def wrapped(*args, **kwargs):
        if current_app.config.get("APP_ENV") != "local" or current_principal() is None:
            raise PreventUpdate
        return callback(*args, **kwargs)

    return wrapped


def _input_error_field_id(field: str) -> str:
    return {
        "candidate_upload": "basic-validation-final-label-input",
        "template_upload": "basic-validation-template-label-input",
        "checks": "basic-validation-check-selection-option-0",
    }.get(field, "basic-validation-final-label-input")


def _form_with_errors(errors: dict[str, str], **values):
    return build_basic_validation_form(errors=errors, **values)


def _form_field_errors(errors, candidate_upload_error, template_upload_error):
    """Avoid rendering a second copy of errors already shown by upload controls."""
    client_reported_fields = set()
    if candidate_upload_error:
        client_reported_fields.add("candidate_upload")
    if template_upload_error:
        client_reported_fields.add("template_upload")
    return {
        error.field: error.message
        for error in errors
        if error.field not in client_reported_fields
    }


def _next_reset_count(value: int | str | None) -> int:
    try:
        return int(value or 0) + 1
    except (TypeError, ValueError):
        return 1


def _restore_validation_display(validation_api, owner_id, job):
    """Rebuild the page view from an owner-scoped job after page re-entry."""
    if not isinstance(job, dict) or not job.get("job_id"):
        return None
    try:
        poll_result = validation_api.poll(owner_id, job["job_id"])
    except Exception:
        return (
            False, "100", "Validation complete", True, None,
            {
                "status": "service_error",
                "message": "We could not restore this validation. Upload your workbooks again and try again.",
            },
            False,
        )
    if not poll_result.complete:
        return (
            False, None, "Checking your workbooks", False,
            build_progress_cancel_action("basic-validation-cancel"), None, True,
        )
    result = (
        poll_result.result.to_dict()
        if poll_result.result is not None
        else poll_result.error.to_dict()
    )
    return False, "100", "Validation complete", True, None, result, False


def register_basic_validation_callbacks(
    app,
    validation_api: BasicValidationApplication,
    owner_scope,
) -> None:
    @app.callback(
        Output("basic-validation-selection-summary", "children"),
        Input("basic-validation-check-selection", "data"),
    )
    @require_local_authenticated_user
    def summarize_selection(selected: list[str] | None):
        return f"{len(selected or [])} of {len(CHECK_OPTIONS)} checks selected."

    @app.callback(
        Output("basic-validation-job", "data"),
        Output("basic-validation-progress-region", "hidden"),
        Output("basic-validation-progress-progress", "value"),
        Output("basic-validation-progress-label", "children"),
        Output("basic-validation-progress-tick", "disabled"),
        Output("basic-validation-progress-cancel-action", "children"),
        Output("basic-validation-results", "children"),
        Output("basic-validation-start", "disabled"),
        Output("basic-validation-final", "contents"),
        Output("basic-validation-final", "filename"),
        Output("basic-validation-template", "contents"),
        Output("basic-validation-template", "filename"),
        Output("basic-validation-error-summary", "children"),
        Output("basic-validation-form", "children"),
        Output("basic-validation-final-label-control", "data-reset-count"),
        Output("basic-validation-template-label-control", "data-reset-count"),
        Output("basic-validation-result-store", "data"),
        Input("basic-validation-start", "n_clicks"),
        State("basic-validation-final", "contents"),
        State("basic-validation-final", "filename"),
        State("basic-validation-template", "contents"),
        State("basic-validation-template", "filename"),
        State("basic-validation-check-selection", "data"),
        State("basic-validation-final-label-upload-error", "data"),
        State("basic-validation-template-label-upload-error", "data"),
        State("basic-validation-job", "data"),
        State("basic-validation-final-label-control", "data-reset-count"),
        State("basic-validation-template-label-control", "data-reset-count"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def begin_validation(
        n_clicks: int | None,
        candidate_contents: str | None,
        candidate_filename: str | None,
        template_contents: str | None,
        template_filename: str | None,
        selected_checks: list[str] | None,
        candidate_upload_error: dict | None,
        template_upload_error: dict | None,
        active_job: dict | None,
        final_reset_count: int | str | None,
        template_reset_count: int | str | None,
    ):
        if not n_clicks:
            raise PreventUpdate
        if candidate_upload_error:
            candidate_contents = None
            candidate_filename = candidate_upload_error.get("filename") or candidate_filename
        if template_upload_error:
            template_contents = None
            template_filename = template_upload_error.get("filename") or template_filename
        request = BasicValidationRequest(
            candidate_contents=candidate_contents,
            candidate_filename=candidate_filename,
            template_contents=template_contents,
            template_filename=template_filename,
            selected_checks=tuple(selected_checks or ()),
        )
        try:
            job_id = validation_api.start(owner_scope(), request)
        except BasicValidationInputError as exc:
            summary = build_error_summary(
                "There is a problem",
                [
                    {
                        "message": error.message,
                        "field_id": _input_error_field_id(error.field),
                    }
                    for error in exc.errors
                ],
                element_id="basic-validation-error-summary-component",
            )
            return (
                None, True, None, "", True, None, None, False,
                no_update, no_update, no_update, no_update,
                summary,
                _form_with_errors(
                    _form_field_errors(
                        exc.errors,
                        candidate_upload_error,
                        template_upload_error,
                    ),
                    candidate_contents=candidate_contents,
                    candidate_filename=candidate_filename,
                    template_contents=template_contents,
                    template_filename=template_filename,
                    selected_checks=selected_checks,
                ),
                no_update, no_update, None,
            )
        except BasicValidationBusyError:
            if active_job and active_job.get("job_id"):
                return (
                    active_job, False, None, "Checking your workbooks", False,
                    build_progress_cancel_action("basic-validation-cancel"),
                    None, True, None, None, None, None, None,
                    no_update,
                    _next_reset_count(final_reset_count),
                    _next_reset_count(template_reset_count),
                    None,
                )
            return (
                None, True, None, "", True, None,
                build_feedback_message(
                    "Validation already in progress",
                    "Wait until your current validation has finished before starting another one.",
                    inset=True,
                ),
                False, no_update, no_update, no_update, no_update, None, no_update,
                no_update, no_update, None,
            )
        except Exception as exc:
            app.server.logger.warning(
                "Basic workbook validation could not start (%s)", type(exc).__name__
            )
            return (
                None, True, None, "", True, None,
                build_feedback_message(
                    "Validation could not be started",
                    "Try again. If the problem continues, report it using the link at the bottom of this page.",
                    inset=True,
                ),
                False, no_update, no_update, no_update, no_update, None, no_update,
                no_update, no_update, None,
            )
        return (
            {"job_id": job_id}, False, None, "Preparing validation", False,
            build_progress_cancel_action("basic-validation-cancel"),
            None, True, None, None, None, None, None,
            no_update,
            _next_reset_count(final_reset_count),
            _next_reset_count(template_reset_count),
            None,
        )

    @app.callback(
        Output("basic-validation-job", "data", allow_duplicate=True),
        Output("basic-validation-progress-region", "hidden", allow_duplicate=True),
        Output("basic-validation-progress-progress", "value", allow_duplicate=True),
        Output("basic-validation-progress-label", "children", allow_duplicate=True),
        Output("basic-validation-progress-tick", "disabled", allow_duplicate=True),
        Output("basic-validation-progress-cancel-action", "children", allow_duplicate=True),
        Output("basic-validation-result-store", "data", allow_duplicate=True),
        Output("basic-validation-start", "disabled", allow_duplicate=True),
        Output("basic-validation-final", "contents", allow_duplicate=True),
        Output("basic-validation-final", "filename", allow_duplicate=True),
        Output("basic-validation-template", "contents", allow_duplicate=True),
        Output("basic-validation-template", "filename", allow_duplicate=True),
        Output("basic-validation-form", "children", allow_duplicate=True),
        Output("basic-validation-final-label-control", "data-reset-count", allow_duplicate=True),
        Output("basic-validation-template-label-control", "data-reset-count", allow_duplicate=True),
        Input("basic-validation-progress-tick", "n_intervals"),
        State("basic-validation-job", "data"),
        State("basic-validation-check-selection", "data"),
        State("basic-validation-final-label-control", "data-reset-count"),
        State("basic-validation-template-label-control", "data-reset-count"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def update_progress(
        tick: int | None,
        job: dict | None,
        selected_checks: list[str] | None,
        final_reset_count: int | str | None,
        template_reset_count: int | str | None,
    ):
        if not job:
            return no_update, True, None, "", True, None, no_update, False, no_update, no_update, no_update, no_update, no_update, no_update, no_update
        if "job_id" not in job:
            return no_update, False, "100", "Validation complete", True, None, job, False, no_update, no_update, no_update, no_update, no_update, no_update, no_update
        poll_result = validation_api.poll(owner_scope(), job["job_id"])
        if poll_result.complete:
            result = (
                poll_result.result.to_dict()
                if poll_result.result is not None
                else poll_result.error.to_dict()
            )
            return (
                None if result.get("status") == "service_error" else no_update,
                False, "100", "Validation complete", True, None, result, False,
                None, None, None, None,
                no_update,
                _next_reset_count(final_reset_count),
                _next_reset_count(template_reset_count),
            )
        label = (
            "Checking your workbooks"
            if (tick or 0) < 40
            else "This may take a few minutes for large workbooks. Keep this page open."
        )
        return no_update, False, None, label, False, build_progress_cancel_action("basic-validation-cancel"), no_update, True, no_update, no_update, no_update, no_update, no_update, no_update, no_update

    @app.callback(
        Output("basic-validation-progress-region", "hidden", allow_duplicate=True),
        Output("basic-validation-progress-progress", "value", allow_duplicate=True),
        Output("basic-validation-progress-label", "children", allow_duplicate=True),
        Output("basic-validation-progress-tick", "disabled", allow_duplicate=True),
        Output("basic-validation-progress-cancel-action", "children", allow_duplicate=True),
        Output("basic-validation-result-store", "data", allow_duplicate=True),
        Output("basic-validation-start", "disabled", allow_duplicate=True),
        Input("url", "pathname"),
        Input("basic-validation-job", "data", allow_optional=True),
        State("basic-validation-job", "data", allow_optional=True),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def restore_validation_after_navigation(pathname, _job_change, job):
        if pathname != "/basic-validation":
            raise PreventUpdate
        restored = _restore_validation_display(validation_api, owner_scope(), job)
        if restored is None:
            raise PreventUpdate
        return restored

    @app.callback(
        Output("basic-validation-job", "data", allow_duplicate=True),
        Output("basic-validation-progress-region", "hidden", allow_duplicate=True),
        Output("basic-validation-progress-progress", "value", allow_duplicate=True),
        Output("basic-validation-progress-label", "children", allow_duplicate=True),
        Output("basic-validation-progress-tick", "disabled", allow_duplicate=True),
        Output("basic-validation-progress-cancel-action", "children", allow_duplicate=True),
        Output("basic-validation-result-store", "data", allow_duplicate=True),
        Output("basic-validation-start", "disabled", allow_duplicate=True),
        Output("basic-validation-final", "contents", allow_duplicate=True),
        Output("basic-validation-final", "filename", allow_duplicate=True),
        Output("basic-validation-template", "contents", allow_duplicate=True),
        Output("basic-validation-template", "filename", allow_duplicate=True),
        Output("basic-validation-form", "children", allow_duplicate=True),
        Output("basic-validation-final-label-control", "data-reset-count", allow_duplicate=True),
        Output("basic-validation-template-label-control", "data-reset-count", allow_duplicate=True),
        Input("basic-validation-cancel", "n_clicks"),
        State("basic-validation-job", "data"),
        State("basic-validation-check-selection", "data"),
        State("basic-validation-final-label-control", "data-reset-count"),
        State("basic-validation-template-label-control", "data-reset-count"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def cancel_validation(
        n_clicks: int | None,
        job: dict | None,
        selected_checks: list[str] | None,
        final_reset_count: int | str | None,
        template_reset_count: int | str | None,
    ):
        if not n_clicks or not job or not job.get("job_id"):
            raise PreventUpdate
        try:
            cancelled = validation_api.cancel(owner_scope(), job["job_id"])
        except Exception as exc:
            app.server.logger.warning("Basic workbook validation could not be cancelled (%s)", type(exc).__name__)
            raise PreventUpdate from None
        if not cancelled:
            raise PreventUpdate
        return (
            None, True, None, "", True, None,
            {"status": "cancelled", "message": "Validation was cancelled. Upload your workbook again to start a new validation."},
            False, None, None, None, None,
            no_update,
            _next_reset_count(final_reset_count),
            _next_reset_count(template_reset_count),
        )

    @app.callback(
        Output("basic-validation-download", "data"),
        Input("basic-validation-download-button", "n_clicks"),
        State("basic-validation-result-store", "data"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def download_results(n_clicks: int | None, result: dict | None):
        if not n_clicks or not result or result.get("status") not in {"passed", "failed", "incomplete"}:
            raise PreventUpdate
        validation_result = BasicValidationResult.from_dict(result)
        return dcc.send_string(
            build_results_csv(validation_result),
            filename=build_results_filename(validation_result.candidate_filename),
        )

    @app.callback(
        Output("basic-validation-results", "children", allow_duplicate=True),
        Input("basic-validation-result-store", "data"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def render_results(result: dict | None):
        if not result:
            return None
        if result.get("status") == "cancelled":
            return build_feedback_message(
                "Validation cancelled",
                result.get("message") or "Upload your workbook again to start a new validation.",
                inset=True,
            )
        if result["status"] == "service_error":
            return build_feedback_message(
                "Validation could not be completed",
                result["message"],
                inset=True,
            )

        status = result["status"]
        if status == "passed":
            title = "Validation complete"
            message = "No issues were found in the selected checks."
        elif status == "failed":
            title = "Your workbook needs changes"
            message = (
                f"{result['error_count']} issues found. Review the results, "
                "correct the workbook and upload it again."
            )
        else:
            title = "Validation finished with checks not run"
            message = "Review the check statuses and reasons below before you rely on this result."

        outcome_rows = []
        for outcome in result["outcomes"]:
            status_text = {
                "passed": "Passed",
                "issues": "Issues found",
                "warning": "Passed with warnings",
                "not_run": "Not run",
            }[outcome["status"]]
            outcome_rows.append(
                [outcome["label"], status_text, str(outcome["issue_count"]), str(outcome["processed_count"])]
            )

        finding_rows = [
            [
                event.get("rule_label", event["rule_code"]),
                event["sheet_name"] or "",
                event["cell_reference"] or "",
                event["description"],
            ]
            for event in result["events"]
            if event["type"] in {"error", "warning"}
        ]
        not_run_events = [event for event in result["events"] if event["type"] == "not_run"]
        not_run_items = [
            f"{event.get('rule_label', event['rule_code'])}: {event['description']}"
            for event in not_run_events
        ]
        return build_validation_results(
            title,
            message,
            result["candidate_filename"],
            outcome_rows,
            finding_rows,
            not_run_items,
            download_button_id="basic-validation-download-button",
            section_id="basic-validation-results-section",
            heading_id="basic-validation-results-heading",
        )
