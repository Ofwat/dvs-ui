"""Thin Dash adapter translating UI events to the testable application flow."""

from __future__ import annotations

from dash import Input, Output, State
from flask import abort, send_file
from io import BytesIO

from .application import DemoPublicFlow, DemoSubmissionRepository, DemoWorkbookValidator
from .demo_template import build_demo_template
from .state_machine import FlowContext, FlowState, TransitionEvent, transition
from .views import PUBLIC_FLOW_PATH, PUBLIC_FLOW_START_PATH
from services.identity.web import authenticated_action, current_principal


_FLOW = DemoPublicFlow(DemoSubmissionRepository(), DemoWorkbookValidator())


def register_public_flow_callbacks(app):
    @app.server.get("/demo-files/AFW_QD_demo.xlsx")
    def download_demo_template():
        if current_principal() is None:
            abort(401)
        return send_file(
            BytesIO(build_demo_template()),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name="AFW_QD_demo.xlsx",
        )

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
            from dash.exceptions import PreventUpdate

            raise PreventUpdate
        context = FlowContext.from_dict(raw_context)
        if context.state is not FlowState.ENTER_SUBMISSION_ID:
            context = transition(context, TransitionEvent.RESET)
        context = _FLOW.submit_submission_id(context, submission_id)
        if context.state is FlowState.SUBMISSION_FOUND:
            path = f"{PUBLIC_FLOW_PATH}/submission-found"
        elif context.state is FlowState.SUBMISSION_CLOSED:
            path = f"{PUBLIC_FLOW_PATH}/closed"
        else:
            path = PUBLIC_FLOW_START_PATH
        return path, context.to_dict()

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
            from dash.exceptions import PreventUpdate

            raise PreventUpdate
        context = _FLOW.continue_to_upload(FlowContext.from_dict(raw_context))
        return f"{PUBLIC_FLOW_PATH}/upload-workbook", context.to_dict()

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("check-public-workbook", "n_clicks", allow_optional=True),
        State("public-workbook-upload", "contents", allow_optional=True),
        State("public-workbook-upload", "filename", allow_optional=True),
        State("public-flow-context", "data"),
        prevent_initial_call=True,
    )
    @authenticated_action
    def check_public_workbook(n_clicks, contents, filename, raw_context):
        if not n_clicks:
            from dash.exceptions import PreventUpdate

            raise PreventUpdate
        context = _FLOW.submit_workbook(FlowContext.from_dict(raw_context), filename, contents)
        if context.state is FlowState.SUCCEEDED:
            path = f"{PUBLIC_FLOW_PATH}/success"
        elif context.state is FlowState.SERVICE_ERROR:
            path = f"{PUBLIC_FLOW_PATH}/upload-workbook"
        else:
            path = f"{PUBLIC_FLOW_PATH}/upload-workbook"
        return path, context.to_dict()

    @app.callback(
        Output("url", "pathname", allow_duplicate=True),
        Output("public-flow-context", "data", allow_duplicate=True),
        Input("reset-public-flow", "n_clicks", allow_optional=True),
        prevent_initial_call=True,
    )
    @authenticated_action
    def reset_public_flow(n_clicks):
        if not n_clicks:
            from dash.exceptions import PreventUpdate

            raise PreventUpdate
        return PUBLIC_FLOW_START_PATH, transition(FlowContext(), TransitionEvent.RESET).to_dict()
