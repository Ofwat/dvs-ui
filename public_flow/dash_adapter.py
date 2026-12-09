"""Dash adapter translating user events to managed public-flow use cases."""

from __future__ import annotations

from dash import Input, Output, State, dcc, no_update
from dash.exceptions import PreventUpdate
from flask import abort, send_file
from io import BytesIO

from application.basic_validation_reports import build_results_csv, build_results_filename
from components.validation_service import build_error_summary
from .application import ManagedPublicFlow
from .state_machine import FlowContext, FlowState, TransitionEvent, transition
from .views import PUBLIC_FLOW_ENTRY_PATH, PUBLIC_FLOW_PATH, PUBLIC_FLOW_START_PATH
from services.identity.web import authenticated_action, current_principal


def _path_for_context(context: FlowContext) -> str:
    if context.state is FlowState.SUBMISSION_FOUND:
        return f"{PUBLIC_FLOW_PATH}/submission-found"
    if context.state is FlowState.SUBMISSION_CLOSED:
        return f"{PUBLIC_FLOW_PATH}/closed"
    if context.state is FlowState.VALIDATING:
        return f"{PUBLIC_FLOW_PATH}/checking-workbook"
    if context.state is FlowState.SUCCEEDED:
        return f"{PUBLIC_FLOW_PATH}/success"
    if context.state is FlowState.NEEDS_CHANGES:
        return f"{PUBLIC_FLOW_PATH}/needs-changes"
    if context.state is FlowState.SERVICE_ERROR:
        return f"{PUBLIC_FLOW_PATH}/upload-workbook"
    if context.state is FlowState.UPLOAD_WORKBOOK:
        return f"{PUBLIC_FLOW_PATH}/upload-workbook"
    return PUBLIC_FLOW_START_PATH


def register_public_flow_callbacks(app, flow: ManagedPublicFlow, owner_id_provider):
    @app.server.get("/submission-files/<submission_id>/template")
    def download_submission_template(submission_id: str):
        if current_principal() is None:
            abort(401)
        owner_id = owner_id_provider()
        try:
            filename, contents = flow.get_template(owner_id, submission_id)
        except LookupError:
            abort(404)
        except Exception:
            abort(503)
        return send_file(
            BytesIO(contents),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=filename,
        )

    @app.callback(
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("url", "pathname"),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def enter_public_flow(pathname, raw_context):
        if pathname != PUBLIC_FLOW_ENTRY_PATH:
            raise PreventUpdate
        return flow.start(FlowContext.from_dict(raw_context)).to_dict()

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
        if context.state is FlowState.START:
            context = flow.start(context)
        context = flow.find_submission(context, owner_id_provider(), submission_id)
        return _path_for_context(context), context.to_dict()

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
        context = flow.continue_to_upload(FlowContext.from_dict(raw_context))
        return _path_for_context(context), context.to_dict()

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Output("public-workbook-upload", "contents"),
        Output("public-workbook-upload", "filename"),
        Input("check-public-workbook", "n_clicks", allow_optional=True),
        State("public-workbook-upload", "contents", allow_optional=True),
        State("public-workbook-upload", "filename", allow_optional=True),
        State("public-workbook-upload-label-upload-error", "data", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def check_public_workbook(n_clicks, contents, filename, upload_error, raw_context):
        if not n_clicks:
            raise PreventUpdate
        if upload_error:
            # The shared GOV.UK file-upload behaviour already shows this error and
            # updates the summary. Keep the current upload mounted so that its
            # file selection and client-managed field error remain intact.
            return no_update, no_update, no_update, no_update
        context = flow.submit_workbook(
            FlowContext.from_dict(raw_context),
            owner_id_provider(),
            filename,
            contents,
        )
        clear_upload = context.state is FlowState.VALIDATING or context.state is FlowState.SERVICE_ERROR
        return (
            _path_for_context(context),
            context.to_dict(),
            None if clear_upload else no_update,
            None if clear_upload else no_update,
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
        updated = flow.poll_validation(context, owner_id_provider())
        if updated == context:
            raise PreventUpdate
        return _path_for_context(updated), updated.to_dict()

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
        updated = flow.cancel_validation(context, owner_id_provider())
        if updated == context:
            raise PreventUpdate
        return _path_for_context(updated), updated.to_dict()

    @app.callback(
        Output("public-validation-download", "data"),
        Input("public-validation-download-button", "n_clicks", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def download_public_results(n_clicks, raw_context):
        context = FlowContext.from_dict(raw_context)
        if not n_clicks or not context.validation_job_id:
            raise PreventUpdate
        result = flow.get_validation_result(owner_id_provider(), context.validation_job_id)
        if not result or result.get("status") == "service_error":
            raise PreventUpdate
        return dcc.send_string(
            build_results_csv(result),
            filename=build_results_filename(context.workbook_filename),
        )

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
        context = transition(
            FlowContext.from_dict(raw_context),
            TransitionEvent.UPLOAD_CORRECTED_WORKBOOK,
        )
        return _path_for_context(context), context.to_dict()

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("reset-public-flow", "n_clicks", allow_optional=True),
        prevent_initial_call=True,
    )
    @authenticated_action
    def reset_public_flow(n_clicks):
        if not n_clicks:
            raise PreventUpdate
        context = transition(FlowContext(), TransitionEvent.RESET)
        return PUBLIC_FLOW_START_PATH, context.to_dict()
