import base64
from pathlib import Path
import secrets
import sys
from datetime import timedelta
from urllib.parse import parse_qs

import os

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import dash
from dash import Input, Output, State, MATCH, dcc, dash_table, html
from dash.exceptions import PreventUpdate

from components.service_navigation import build_service_navigation
from components.header import build_auth_widget, build_header
from components.footer import build_footer
from components.component_preview import (
    build_component_preview,
    register_component_preview_callbacks,
)
from components.validation_service import build_service_footer
from components.phase import build_phase
from pages import DEFAULT_PAGE, get_navigation_pages, get_page_by_path
from pages.basic_validation import register_basic_validation_callbacks
from application.basic_validation import BasicValidationApplication
from application.version import get_application_version
from services.local_basic_validation_jobs import LocalBasicValidationJobs
from pages.mockup_flow_preview import (
    FLOW_PREVIEW_PATH,
    build_admin_context,
    build_mockup_preview_index,
    get_admin_navigation_path,
    get_mockup_audience,
    get_mockup_screen,
)
from pages.data_validation_service import register_online_mode_callbacks
from pages.dimension_loader_service import register_dimension_loader_callbacks
from pages.interim_solution_service import register_interim_solution_callbacks
from template_utils import build_index_string
from env_utils import load_env
from services.identity import (
    EntraWebIdentityProvider,
    IdentityService,
    IdentitySettings,
    LocalAccountProvider,
    LocalInteractiveIdentityProvider,
    MicrosoftGraphProfileClient,
    current_principal,
    current_session_scope,
    log_page_view,
    register_identity_routes,
)
from services.identity.views import build_sign_in_page
from services.identity.web import safe_local_path
from public_flow.application import ManagedPublicFlow, SampleSubmissionRepository, SampleTemplateRepository
from public_flow.dash_adapter import register_public_flow_callbacks
from public_flow.state_machine import FlowContext, FlowState
from public_flow.views import PUBLIC_FLOW_PATH, build_public_flow_page


load_env()
APP_VERSION = get_application_version(Path(__file__).resolve().parent)
DEFAULT_APP_ENV = "production" if os.getenv("WEBSITE_SITE_NAME") else "local"
APP_ENV = os.getenv("APP_ENV", DEFAULT_APP_ENV).strip().casefold()
identity_settings = IdentitySettings.from_environment()
configured_secret = os.getenv("DASH_SECRET_KEY")
if os.getenv("WEBSITE_SITE_NAME") and APP_ENV == "local":
    raise RuntimeError("APP_ENV cannot be local when running on Azure App Service.")
if APP_ENV != "local" and not configured_secret:
    raise RuntimeError("DASH_SECRET_KEY must be set outside local development.")
if APP_ENV != "local" and not identity_settings.entra_web_configured:
    raise RuntimeError("Entra identity settings must be configured outside local development.")

app = dash.Dash(__name__, suppress_callback_exceptions=True)
app.title = "Validation Service – GOV.UK"
app.server.secret_key = configured_secret or secrets.token_urlsafe(32)
app.server.config.update(
    PERMANENT_SESSION_LIFETIME=timedelta(hours=1),
    MAX_CONTENT_LENGTH=(100 * 1024 * 1024 * 4 // 3) + (1024 * 1024),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=APP_ENV != "local",
    SESSION_REFRESH_EACH_REQUEST=False,
)
graph_profile_client = MicrosoftGraphProfileClient()
identity_service = IdentityService(
    identity_settings,
    web_sign_in=EntraWebIdentityProvider(identity_settings, graph_profile_client),
    interactive_sign_in=LocalInteractiveIdentityProvider(identity_settings, graph_profile_client),
    local_account=LocalAccountProvider(),
)
register_identity_routes(app.server, identity_service)
app.index_string = build_index_string()

initial_page = DEFAULT_PAGE
initial_nav_items = get_navigation_pages() if initial_page.get("nav") else []

app.layout = html.Div(
    className="refactor-app",
    children=[
        dcc.Location(id="url", refresh=False),
        dcc.Store(id="public-flow-context", data=FlowContext().to_dict(), storage_type="memory"),
        html.A(
            "Skip to main content",
            href="#main-content",
            className="govuk-skip-link",
            **{"data-module": "govuk-skip-link"},
        ),
        html.Header(
            className="govuk-template__header",
            children=[
                build_header(),
                html.Div(
                    id="service-navigation-wrapper",
                    className=initial_page["nav_class"],
                    children=[
                        html.Div(
                            id="service-navigation",
                            children=build_service_navigation(
                                initial_nav_items,
                                active_path=initial_page["path"],
                                class_name=initial_page["nav_class"],
                                auth_widget=build_auth_widget(),
                            ),
                        ),
                    ],
                ),
                html.Div(id="phase-banner-slot", children=build_phase()),
            ],
        ),
        html.Div(id="masthead-slot", children=initial_page["masthead"]),
        html.Main(
            id="main-content",
            className="govuk-width-container",
            children=initial_page["content"],
        ),
        html.Div(
            id="global-footer",
            children=build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                source_href="#source-code",
                version=APP_VERSION,
            ),
        ),
    ],
)

register_online_mode_callbacks(app)
basic_validation_api = BasicValidationApplication(LocalBasicValidationJobs())
register_basic_validation_callbacks(app, basic_validation_api, current_session_scope)
managed_public_flow = ManagedPublicFlow(
    SampleSubmissionRepository(),
    SampleTemplateRepository(),
    basic_validation_api,
)
register_public_flow_callbacks(app, managed_public_flow, current_session_scope)
register_dimension_loader_callbacks(app)
register_interim_solution_callbacks(app)
register_component_preview_callbacks(app)


@app.callback(
    Output("auth-widget", "children"),
    Input("url", "pathname"),
)
def render_auth_widget(_pathname: str | None):
    if _pathname and _pathname.startswith(f"{FLOW_PREVIEW_PATH}/"):
        principal = current_principal()
        if principal and principal.auth_method == "local":
            return build_auth_widget(principal.to_header_identity())
        slug = _pathname.removeprefix(f"{FLOW_PREVIEW_PATH}/").strip("/")
        audience = get_mockup_audience(slug)
        if audience == "public-signed-out":
            return build_auth_widget()
        if audience == "public":
            return build_auth_widget(
                {
                    "signed_in": True,
                    "display_name": "Leonhard Euler",
                    "organisation_name": "Anglian Water",
                },
                logout_button_id="flow-preview-signout",
            )
        if audience in {"admin", "admin-add"}:
            return build_auth_widget(
                {
                    "signed_in": True,
                    "display_name": "Pierre-Simon Laplace",
                    "organisation_name": "Ofwat",
                },
                logout_button_id="flow-preview-signout",
            )
        if audience == "admin-signed-out":
            return build_auth_widget()

    principal = current_principal()
    return build_auth_widget(principal.to_header_identity() if principal else None)


@app.callback(
    Output("service-navigation-wrapper", "className"),
    Output("service-navigation", "children"),
    Output("phase-banner-slot", "children"),
    Output("masthead-slot", "children"),
    Output("main-content", "children"),
    Output("global-footer", "children"),
    Output("global-footer", "style"),
    Input("url", "pathname"),
    Input("url", "search"),
    Input("public-flow-context", "data"),
)
def render_page(pathname: str | None, search: str | None, flow_context_data: dict | None):
    try:
        triggered_props = [item.get("prop_id", "") for item in dash.callback_context.triggered]
    except Exception:
        triggered_props = []
    if not triggered_props or any(prop.startswith(("url.pathname", "url.search")) for prop in triggered_props):
        log_page_view(current_principal(), pathname)

    if pathname and pathname.rstrip("/") == "/auth":
        query = parse_qs((search or "").lstrip("?"))
        next_path = safe_local_path((query.get("next") or [None])[0], "/")
        error = (query.get("error") or [None])[0]
        return (
            "govuk-service-navigation",
            build_service_navigation([], class_name="govuk-service-navigation"),
            build_phase(),
            [],
            build_sign_in_page(
                identity_service.sign_in_options(),
                next_path=next_path,
                principal=current_principal(),
                error=error,
            ),
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                source_href="#source-code",
                version=APP_VERSION,
            ),
            {},
        )

    if pathname and (
        pathname.rstrip("/") == PUBLIC_FLOW_PATH
        or pathname.rstrip("/").startswith(f"{PUBLIC_FLOW_PATH}/")
    ):
        if not current_principal():
            requested_path = safe_local_path(pathname.rstrip("/"), "/public-flow/start")
            if search:
                requested_path = f"{requested_path}{search if search.startswith('?') else f'?{search}'}"
            return (
                "govuk-service-navigation",
                build_service_navigation([], class_name="govuk-service-navigation"),
                build_phase(),
                [],
                build_sign_in_page(identity_service.sign_in_options(), next_path=requested_path),
                build_service_footer(
                    help_href=f"{FLOW_PREVIEW_PATH}/help",
                    report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                    source_href="#source-code",
                    version=APP_VERSION,
                ),
                {},
            )
        path = pathname.rstrip("/")
        screen = path.removeprefix(PUBLIC_FLOW_PATH).strip("/") or "submission-id"
        context = FlowContext.from_dict(flow_context_data)
        validation_result = None
        if context.validation_job_id and context.state in {
            FlowState.SUCCEEDED,
            FlowState.NEEDS_CHANGES,
        }:
            validation_result = managed_public_flow.get_validation_result(
                current_session_scope(), context.validation_job_id
            )
        return (
            "govuk-service-navigation",
            build_service_navigation([], class_name="govuk-service-navigation"),
            build_phase(feedback_href=f"{FLOW_PREVIEW_PATH}/help", feedback_text="get help with the service"),
            [],
            build_public_flow_page(screen, context, validation_result),
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                source_href="#source-code",
                version=APP_VERSION,
            ),
            {},
        )

    if pathname and pathname.rstrip("/") == "/component-preview":
        return (
            "govuk-service-navigation",
            build_service_navigation([], class_name="govuk-service-navigation"),
            build_phase(feedback_href="#component-preview-feedback", feedback_text="give your feedback"),
            [],
            build_component_preview(version=APP_VERSION),
            None,
            {"display": "none"},
        )

    if pathname and pathname.rstrip("/") == FLOW_PREVIEW_PATH:
        return (
            "govuk-service-navigation",
            build_service_navigation([], class_name="govuk-service-navigation"),
            build_phase(feedback_href=f"{FLOW_PREVIEW_PATH}/help", feedback_text="get help with the service"),
            [],
            build_mockup_preview_index(),
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                source_href="#source-code",
                version=APP_VERSION,
            ),
            {},
        )

    if pathname and pathname.startswith(f"{FLOW_PREVIEW_PATH}/"):
        slug = pathname.removeprefix(f"{FLOW_PREVIEW_PATH}/").strip("/")
        audience = get_mockup_audience(slug)
        content = get_mockup_screen(slug)
        if content is None:
            content = html.Div(
                [
                    html.H1("Page not found", className="govuk-heading-xl"),
                    html.P("This mockup preview screen does not exist.", className="govuk-body"),
                    dcc.Link("View all preview screens", href=FLOW_PREVIEW_PATH, className="govuk-link"),
                ]
            )
        admin_navigation = audience in {"admin", "admin-add"}
        nav_items = [
            {"label": "Manage submissions", "path": f"{FLOW_PREVIEW_PATH}/manage-submissions"},
            {"label": "Add submission", "path": f"{FLOW_PREVIEW_PATH}/add-submission"},
            {"label": "Test submission", "path": "/public-flow/start"},
        ]
        active_path = get_admin_navigation_path(slug) if admin_navigation else ""
        nav_children = build_service_navigation(
            nav_items if admin_navigation else [],
            active_path=active_path,
            class_name="govuk-service-navigation",
        )
        return (
            "govuk-service-navigation",
            nav_children,
            build_phase(feedback_href=f"{FLOW_PREVIEW_PATH}/help", feedback_text="get help with the service"),
            build_admin_context() if admin_navigation else [],
            content,
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                source_href="#source-code",
                version=APP_VERSION,
            ),
            {},
        )

    page = get_page_by_path(pathname)
    nav_children = build_service_navigation(
        get_navigation_pages() if page.get("nav") else [],
        active_path=page["path"],
        class_name=page["nav_class"],
    )
    return (
        page["nav_class"],
        nav_children,
        build_phase(),
        page["masthead"],
        page["content"],
        (
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                source_href="#source-code",
                version=APP_VERSION,
            )
            if page["path"] in {"/", "/basic-validation"}
            else build_footer()
        ),
        {},
    )


def decode_upload_content(upload_data: dict | None) -> bytes | None:
    if not upload_data or "contents" not in upload_data:
        return None
    contents = upload_data["contents"]
    if not contents:
        return None

    _, b64 = contents.split(",", 1)
    return base64.b64decode(b64, validate=True)


def df_to_table(df):
    if df.empty:
        return html.P("No issues found", className="govuk-body")

    return dash_table.DataTable(
        data=df.to_dict("records"),
        columns=[{"name": col, "id": col} for col in df.columns],
        sort_action="native",
        filter_action="native",
        page_action="none",
        style_table={"overflowX": "auto"},
        style_cell={"textAlign": "left", "minWidth": "120px", "whiteSpace": "normal"},
        style_header={"fontWeight": "bold"},
    )


@app.callback(
    Output({"type": "service-upload-store", "index": MATCH, "role": MATCH}, "data"),
    Input({"type": "service-detail-upload", "index": MATCH, "role": MATCH}, "contents"),
    State({"type": "service-detail-upload", "index": MATCH, "role": MATCH}, "filename"),
    State({"type": "service-detail-upload", "index": MATCH, "role": MATCH}, "id"),
    prevent_initial_call=True,
)
def update_upload_status(contents: str | None, filename: str | None, upload_id: dict | None):
    if not contents or not upload_id:
        raise PreventUpdate

    filename_text = filename or "Unnamed file"
    return {
        "contents": contents,
        "filename": filename_text,
        "service_index": upload_id.get("index"),
        "role": upload_id.get("role"),
    }


@app.callback(
    Output({"type": "union-table", "index": MATCH}, "children"),
    Input({"type": "service-upload-store", "index": MATCH, "role": "template"}, "data"),
    Input({"type": "service-upload-store", "index": MATCH, "role": "final"}, "data"),
)
def update_union_table(template_data, final_data):
    if not template_data or not final_data:
        raise PreventUpdate

    # Defer the workbook-validation stack until the offline upload flow actually needs it.
    from example_dqchecks import perform_checks

    template_bytes = decode_upload_content(template_data)
    final_bytes = decode_upload_content(final_data)
    if not template_bytes or not final_bytes:
        raise PreventUpdate

    union_df = perform_checks(template_bytes, final_bytes)
    return df_to_table(union_df)




if __name__ == "__main__":
    # Keep the process-local job adapter in one web process during local runs.
    app.run(debug=True, use_reloader=False, dev_tools_ui=False)
