"""Dash web adapter for the basic validation application API."""

from __future__ import annotations

from functools import wraps
from math import isfinite
from time import time
from uuid import uuid4
from urllib.parse import unquote

from dash import Input, Output, State, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate
from flask import current_app

from application.basic_validation import BasicValidationApplication, estimate_validation_seconds
from application.basic_validation_reports import build_results_ods, build_results_filename
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    CHECKING_WORKBOOKS,
    BasicValidationRequest,
    BasicValidationResult,
)
from components.validation_service import (
    build_error_summary,
    build_feedback_message,
    build_progress_cancel_action,
    build_validation_progress_content,
)
from pages.basic_validation import (
    build_basic_validation_detail,
    build_basic_validation_form,
    build_basic_validation_summary,
)
from services.identity.web import current_principal
from web.audit_log import record_request_event, upload_diagnostics


_POLL_FAILURE_LIMIT = 3
_POLL_RETRY_MESSAGE = (
    "We are having trouble checking progress. We will keep trying. "
    "You can cancel validation if needed."
)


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


def _client_job_id(job: object) -> str | None:
    """Read an opaque job ID from the untrusted browser store."""
    if not isinstance(job, dict):
        return None
    job_id = job.get("job_id")
    if not isinstance(job_id, str) or not job_id or len(job_id) > 255:
        return None
    return job_id


def _client_poll_failure_count(job: object) -> int:
    failures = job.get("poll_failures", 0) if isinstance(job, dict) else 0
    if isinstance(failures, bool) or not isinstance(failures, int) or failures < 0:
        return 0
    return min(failures, _POLL_FAILURE_LIMIT)


def _job_start_time(job: object) -> float:
    value = job.get("started_at") if isinstance(job, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        return time()
    if value <= 0:
        return time()
    return min(time(), max(0.0, float(value)))


def _job_estimate(job: object) -> int | None:
    value = job.get("estimated_seconds") if isinstance(job, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return min(value, 1_800)


def _progress_children(stage: str, job: object):
    started_at = _job_start_time(job)
    return build_validation_progress_content(
        stage,
        elapsed_seconds=int(min(86_400, max(0.0, time() - started_at))),
        estimated_seconds=_job_estimate(job),
        element_id="basic-validation-progress",
    )


def _record_validation_uploads(event_type, correlation_id, status, candidate, template, checks):
    for field, diagnostic in (("candidate_upload", candidate), ("template_upload", template)):
        filename, file_size, file_hash = diagnostic
        if filename or file_size is not None or file_hash:
            record_request_event(
                event_type,
                target_id=field,
                target_type="file",
                filename=filename,
                file_size_bytes=file_size,
                file_sha256=file_hash,
                checks_selected=checks,
                status=status,
                correlation_id=correlation_id,
            )


def _poll_failure_state(job: object) -> tuple[dict[str, object], object]:
    """Track bounded display feedback while retaining the opaque active job ID."""
    job_id = _client_job_id(job)
    failures = min(_client_poll_failure_count(job) + 1, _POLL_FAILURE_LIMIT)
    updated = dict(job) if isinstance(job, dict) else {}
    updated.update({"job_id": job_id or "", "poll_failures": failures})
    label = (
        _POLL_RETRY_MESSAGE
        if failures >= _POLL_FAILURE_LIMIT
        else _progress_children(CHECKING_WORKBOOKS, updated)
    )
    return updated, label


def _restore_validation_display(validation_api, owner_id, job):
    """Rebuild the page view from an owner-scoped job after page re-entry."""
    job_id = _client_job_id(job)
    if job_id is None:
        return None
    try:
        poll_result = validation_api.poll(owner_id, job_id)
    except Exception:
        return (
            False, None, _POLL_RETRY_MESSAGE, False,
            build_progress_cancel_action("basic-validation-cancel"), None, True,
        )
    if not poll_result.complete:
        return (
            False, None, _progress_children(poll_result.stage, job), False,
            build_progress_cancel_action("basic-validation-cancel"), None, True,
        )
    result = (
        poll_result.result.to_dict()
        if poll_result.result is not None
        else poll_result.error.to_dict()
    )
    return True, None, "", True, None, result, False


def _result_view_for_fragment(result: dict | None, fragment: str | None):
    """Choose the summary by default and a check detail only for its explicit fragment."""
    if result is None:
        return None
    if not isinstance(result, dict) or not result:
        return build_feedback_message(
            "Results are no longer available",
            "Upload your workbooks again to run the validation checks.",
            inset=True,
        )
    status = result.get("status")
    if status == "busy":
        message = result.get("message")
        return build_feedback_message(
            "Validation could not be started",
            message[:500]
            if isinstance(message, str) and message
            else "A validation is still running or stopping. Try again shortly.",
            inset=True,
        )
    if status == "cancelled":
        message = result.get("message")
        return build_feedback_message(
            "Validation cancelled",
            message[:500] if isinstance(message, str) and message else "Validation was cancelled. Upload your workbook again to start a new validation.",
            inset=True,
        )
    if status in {"service_error", "input_error"}:
        message = result.get("message")
        return build_feedback_message(
            "Validation could not be completed"
            if status == "service_error"
            else "Workbook could not be processed",
            message[:500] if isinstance(message, str) and message else "Upload your workbooks again and try the validation.",
            inset=True,
        )

    if (
        status not in {"passed", "failed", "incomplete"}
        or not isinstance(result.get("candidate_filename"), str)
        or not isinstance(result.get("outcomes"), (list, tuple))
        or not isinstance(result.get("events"), (list, tuple))
    ):
        return build_feedback_message(
            "Results are no longer available",
            "Upload your workbooks again to run the validation checks.",
            inset=True,
        )

    try:
        detail_prefix = "#basic-validation-detail-"
        if fragment and fragment.startswith(detail_prefix):
            rule_code = unquote(fragment.removeprefix(detail_prefix))
            has_event = any(event.get("rule_code") == rule_code for event in result["events"])
            if has_event:
                return build_basic_validation_detail(rule_code, result)
        return build_basic_validation_summary(result)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        # The result store is browser-controlled. Bad or stale serialized data
        # should lead to a recovery path, not a failed Dash callback.
        return build_feedback_message(
            "Results are no longer available",
            "Upload your workbooks again to run the validation checks.",
            inset=True,
        )


def _should_preserve_result_view(triggered_properties, fragment: str | None) -> bool:
    """Keep a detail view mounted when only an in-page anchor such as pagination changes."""
    is_hash_only_navigation = set(triggered_properties) == {"url.hash"}
    is_results_navigation = fragment == "#basic-validation-results"
    is_detail_navigation = bool(fragment and fragment.startswith("#basic-validation-detail-"))
    return is_hash_only_navigation and not is_results_navigation and not is_detail_navigation


def register_basic_validation_callbacks(
    app,
    validation_api: BasicValidationApplication,
    owner_scope,
) -> None:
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
        Output("basic-validation-operation", "data"),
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
        State("basic-validation-operation", "data"),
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
        operation_id: str | None,
    ):
        if not n_clicks:
            raise PreventUpdate
        candidate_diagnostic = upload_diagnostics(candidate_contents, candidate_filename)
        template_diagnostic = upload_diagnostics(template_contents, template_filename)
        if candidate_upload_error:
            if not isinstance(candidate_upload_error, dict):
                candidate_upload_error = None
        if template_upload_error and not isinstance(template_upload_error, dict):
            template_upload_error = None
        if not isinstance(active_job, dict):
            active_job = None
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
            selected_checks=tuple(selected_checks) if isinstance(selected_checks, (list, tuple)) else (),
        )
        selected_check_ids = request.selected_checks
        try:
            job_id = validation_api.start(
                owner_scope(),
                request,
                operation_id=operation_id,
            )
        except BasicValidationInputError as exc:
            correlation_id = uuid4().hex
            _record_validation_uploads(
                "validation_rejected", correlation_id, "input_error",
                candidate_diagnostic, template_diagnostic, selected_check_ids,
            )
            record_request_event(
                "validation_rejected", target_id="basic-validation-start", target_type="button",
                status="input_error", checks_selected=selected_check_ids, correlation_id=correlation_id,
            )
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
                no_update, no_update, None, no_update,
            )
        except BasicValidationBusyError:
            correlation_id = uuid4().hex
            _record_validation_uploads(
                "validation_rejected", correlation_id, "busy",
                candidate_diagnostic, template_diagnostic, selected_check_ids,
            )
            record_request_event(
                "validation_rejected", target_id="basic-validation-start", target_type="button",
                status="busy", checks_selected=selected_check_ids, correlation_id=correlation_id,
            )
            if active_job and active_job.get("job_id"):
                return (
                    active_job, False, None, _progress_children(CHECKING_WORKBOOKS, active_job), False,
                    build_progress_cancel_action("basic-validation-cancel"),
                    None, True, None, None, None, None, None,
                    no_update,
                    _next_reset_count(final_reset_count),
                    _next_reset_count(template_reset_count),
                    None,
                    no_update,
                )
            return (
                None, True, None, "", True, None,
                no_update,
                False, no_update, no_update, no_update, no_update, None, no_update,
                no_update, no_update,
                {
                    "status": "busy",
                    "message": "A validation is still running or stopping. Try again shortly.",
                },
                no_update,
            )
        except Exception as exc:
            correlation_id = uuid4().hex
            _record_validation_uploads(
                "validation_service_error", correlation_id, type(exc).__name__,
                candidate_diagnostic, template_diagnostic, selected_check_ids,
            )
            record_request_event(
                "validation_service_error", target_id="basic-validation-start", target_type="button",
                status=type(exc).__name__, checks_selected=selected_check_ids, correlation_id=correlation_id,
            )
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
                no_update, no_update, None, no_update,
            )
        _record_validation_uploads(
            "validation_started", job_id, "queued",
            candidate_diagnostic, template_diagnostic, selected_check_ids,
        )
        record_request_event(
            "validation_started", target_id="basic-validation-start", target_type="button",
            status="queued", checks_selected=selected_check_ids, correlation_id=job_id,
        )
        new_job = {
            "job_id": job_id,
            "started_at": time(),
            "estimated_seconds": estimate_validation_seconds(request),
        }
        return (
            new_job, False, None, _progress_children(CHECKING_WORKBOOKS, new_job), False,
            build_progress_cancel_action("basic-validation-cancel"),
            None, True, None, None, None, None, None,
            _form_with_errors({}, selected_checks=selected_checks),
            _next_reset_count(final_reset_count),
            _next_reset_count(template_reset_count),
            None,
            uuid4().hex,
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
        job_id = _client_job_id(job)
        if not job_id:
            return no_update, True, None, "", True, None, no_update, False, no_update, no_update, no_update, no_update, no_update, no_update, no_update
        try:
            poll_result = validation_api.poll(owner_scope(), job_id)
        except Exception as exc:
            previous_failures = _client_poll_failure_count(job)
            updated_job, retry_label = _poll_failure_state(job)
            log_poll_error = (
                app.server.logger.warning
                if updated_job["poll_failures"] == _POLL_FAILURE_LIMIT
                and previous_failures < _POLL_FAILURE_LIMIT
                else app.server.logger.debug
            )
            log_poll_error(
                "Basic workbook validation status poll failed (%s)", type(exc).__name__
            )
            return (
                updated_job, False, None, retry_label, False,
                build_progress_cancel_action("basic-validation-cancel"),
                no_update, True, no_update, no_update, no_update, no_update,
                no_update, no_update, no_update,
            )
        if poll_result.complete:
            result = (
                poll_result.result.to_dict()
                if poll_result.result is not None
                else poll_result.error.to_dict()
            )
            if result.get("status") == "service_error":
                record_request_event(
                    "validation_service_error", target_id="basic-validation", target_type="job",
                    status=result.get("status", "service_error"), correlation_id=job_id,
                )
            else:
                outcome_counts = {
                    item.get("rule_code", ""): int(item.get("issue_count", 0))
                    for item in result.get("outcomes", [])
                    if isinstance(item, dict)
                }
                record_request_event(
                    "validation_completed", target_id="basic-validation", target_type="job",
                    status=result.get("status", "completed"),
                    checks_selected=tuple(outcome_counts), error_counts=outcome_counts,
                    correlation_id=job_id,
                )
            return (
                None if result.get("status") == "service_error" else no_update,
                True, None, "", True, None, result, False,
                None, None, None, None,
                no_update,
                _next_reset_count(final_reset_count),
                _next_reset_count(template_reset_count),
            )
        label = _progress_children(poll_result.stage, job)
        updated_job = (
            {**job, "job_id": job_id, "poll_failures": 0}
            if _client_poll_failure_count(job)
            else no_update
        )
        return updated_job, False, None, label, False, build_progress_cancel_action("basic-validation-cancel"), no_update, True, no_update, no_update, no_update, no_update, no_update, no_update, no_update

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
        job_id = _client_job_id(job)
        if not n_clicks or not job_id:
            raise PreventUpdate
        try:
            cancelled = validation_api.cancel(owner_scope(), job_id)
        except Exception as exc:
            app.server.logger.warning("Basic workbook validation could not be cancelled (%s)", type(exc).__name__)
            return (
                job, False, None, _POLL_RETRY_MESSAGE, False,
                build_progress_cancel_action("basic-validation-cancel"),
                no_update, True, no_update, no_update, no_update, no_update,
                no_update, no_update, no_update,
            )
        if not cancelled:
            try:
                validation_api.poll(owner_scope(), job_id)
            except Exception as exc:
                app.server.logger.warning(
                    "Basic workbook validation could not be stopped (%s)", type(exc).__name__
                )
                return (
                    job, False, None, _POLL_RETRY_MESSAGE, False,
                    build_progress_cancel_action("basic-validation-cancel"),
                    no_update, True, no_update, no_update, no_update, no_update,
                    no_update, no_update, no_update,
                )
            raise PreventUpdate
        record_request_event(
            "validation_cancelled", target_id="basic-validation", target_type="job",
            status="cancelled", correlation_id=job_id,
        )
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
        Output("basic-validation-results", "children", allow_duplicate=True),
        Input("basic-validation-download-button", "n_clicks"),
        State("basic-validation-job", "data"),
        State("basic-validation-result-store", "data"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def download_results(
        n_clicks: int | None,
        job: dict | None,
        current_result: dict | None,
    ):
        job_id = _client_job_id(job)
        if not n_clicks or not job_id:
            raise PreventUpdate
        try:
            poll_result = validation_api.poll(owner_scope(), job_id)
        except Exception as exc:
            app.server.logger.warning(
                "Basic workbook results could not be loaded (%s)", type(exc).__name__
            )
            summary = None
            if isinstance(current_result, dict):
                try:
                    summary = build_basic_validation_summary(
                        BasicValidationResult.from_dict(current_result).to_dict()
                    )
                except (KeyError, TypeError, ValueError):
                    summary = None
            return no_update, html.Div(
                [
                    *([summary] if summary is not None else []),
                    build_feedback_message(
                        "Results could not be downloaded",
                        "We could not retrieve the results. Try again in a moment.",
                        inset=True,
                    ),
                ]
            )
        if not poll_result.complete or poll_result.result is None:
            raise PreventUpdate
        validation_result = poll_result.result
        summary = build_basic_validation_summary(validation_result.to_dict())
        try:
            download = dcc.send_bytes(
                build_results_ods(validation_result),
                filename=build_results_filename(validation_result.candidate_filename),
                type="application/vnd.oasis.opendocument.spreadsheet",
            )
        except Exception as exc:
            app.server.logger.warning(
                "Basic workbook report could not be generated (%s)", type(exc).__name__
            )
            return no_update, html.Div(
                [
                    summary,
                    build_feedback_message(
                        "Results could not be downloaded",
                        "We could not create the Excel report. Try again in a moment.",
                        inset=True,
                    ),
                ]
            )
        return download, summary

    @app.callback(
        Output("basic-validation-results", "children", allow_duplicate=True),
        Input("basic-validation-result-store", "data"),
        Input("url", "hash"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def render_results(result: dict | None, fragment: str | None):
        if _should_preserve_result_view(ctx.triggered_prop_ids, fragment):
            raise PreventUpdate
        return _result_view_for_fragment(result, fragment)

    @app.callback(
        Output("url", "hash", allow_duplicate=True),
        Input("basic-validation-start", "n_clicks"),
        prevent_initial_call=True,
    )
    @require_local_authenticated_user
    def reset_result_detail_on_new_validation(n_clicks: int | None):
        if not n_clicks:
            raise PreventUpdate
        return "#basic-validation-results"
