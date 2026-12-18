import base64
import atexit
from pathlib import Path
import secrets
import sys
import threading
from datetime import timedelta
from urllib.parse import parse_qs

import os

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import dash
from dash import Input, Output, State, MATCH, ctx, dcc, dash_table, html, no_update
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
from pages.audit_logs import build_audit_logs_page
from pages.home import build_home_content
from web.basic_validation import register_basic_validation_callbacks
from application.basic_validation import BasicValidationApplication
from services.validation_job_composition import build_validation_jobs
from application.version import get_application_version
from services.github_desktop_updates import GitHubDesktopUpdateService
from services.local_desktop_update_jobs import LocalDesktopUpdateJobs
from services.windows_desktop_restart import WindowsDesktopRestart
from services.desktop_update_preparation import prepare_desktop_update
from application.desktop_updates import DesktopUpdateApplication
from components.validation_service import (
    build_action_group,
    build_primary_button,
    build_progress_region,
    register_pagination_callbacks,
    build_secondary_button,
    build_update_banner,
)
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
    LocalBrowserIdentityProvider,
    MicrosoftGraphProfileClient,
    current_principal,
    current_session_scope,
    log_page_view,
    register_identity_routes,
)
from services.identity.views import build_sign_in_page
from services.identity.web import safe_local_path
from services.audit_log_composition import build_audit_log_application
from web.audit_log import register_audit_routes
from public_flow.application import ManagedPublicFlow
from public_flow.authorization import can_access_context
from public_flow.dash_adapter import register_public_flow_callbacks
from public_flow.navigation import screen_for_context
from public_flow.state_machine import FlowContext, FlowState
from public_flow.views import PUBLIC_FLOW_NEW_SUBMISSION_PATH, PUBLIC_FLOW_PATH, build_public_flow_page
from admin_flow.application import AdminManagementApplication
from admin_flow.dash_adapter import register_admin_callbacks
from admin_flow.file_validation import AdminConfigurationFileValidator
from admin_flow.public_adapter import ConfiguredSubmissionRepository, ConfiguredTemplateRepository
from admin_flow.sqlite_repository import SQLiteAdminConfigurationRepository
from admin_flow.views import render_admin_page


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

app = dash.Dash(__name__, suppress_callback_exceptions=True, update_title=None)
app.title = "Validation Service – GOV.UK"
app.server.secret_key = configured_secret or secrets.token_urlsafe(32)
app.server.config.update(
    APP_ENV=APP_ENV,
    APPLICATION_VERSION=APP_VERSION,
    LOCAL_AUTH_REDIRECT_URI=identity_settings.redirect_uri if APP_ENV == "local" else "",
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
    local_browser_sign_in=LocalBrowserIdentityProvider(identity_settings),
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
        dcc.Store(id="desktop-update-state", data={"status": "idle"}, storage_type="memory"),
        dcc.Store(id="desktop-update-action", data={"action": "", "sequence": 0}, storage_type="memory"),
        dcc.Interval(id="desktop-update-tick", interval=2000, n_intervals=0),
        dcc.Store(id="public-flow-context", data=FlowContext().to_dict(), storage_type="session"),
        dcc.Store(id="public-workbook-upload-payload", data=None, storage_type="memory"),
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
        html.Div(id="desktop-update-slot", className="govuk-width-container"),
        html.Div(id="masthead-slot", children=initial_page["masthead"]),
        html.Main(
            id="main-content",
            className="govuk-width-container govuk-!-padding-bottom-8",
            children=initial_page["content"],
        ),
        html.Div(
            id="global-footer",
            children=build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                version=APP_VERSION,
            ),
        ),
    ],
)

register_online_mode_callbacks(app)
basic_validation_jobs = build_validation_jobs(APP_ENV)
basic_validation_api = BasicValidationApplication(basic_validation_jobs)
if APP_ENV == "local":
    atexit.register(basic_validation_api.shutdown)
register_basic_validation_callbacks(app, basic_validation_api, current_session_scope)
admin_database_path = os.getenv(
    "DVS_DATABASE_PATH",
    str(Path(__file__).resolve().parent / "instance" / "validation_service.sqlite3"),
)
admin_configuration_repository = SQLiteAdminConfigurationRepository(admin_database_path)
audit_log_application = build_audit_log_application(APP_ENV, admin_database_path)
app.server.extensions["audit_log_api"] = audit_log_application
register_audit_routes(app.server)
admin_management = AdminManagementApplication(
    admin_configuration_repository,
    AdminConfigurationFileValidator(),
)
managed_public_flow = ManagedPublicFlow(
    ConfiguredSubmissionRepository(admin_configuration_repository),
    ConfiguredTemplateRepository(admin_configuration_repository),
    basic_validation_api,
)
register_admin_callbacks(app, admin_management, managed_public_flow)
register_public_flow_callbacks(app, managed_public_flow, current_session_scope)
register_dimension_loader_callbacks(app)
register_interim_solution_callbacks(app)
register_component_preview_callbacks(app)
register_pagination_callbacks(app)

_desktop_port_value = os.getenv("DVS_DESKTOP_PORT", "").strip()
DESKTOP_RESTART_MESSAGE = (
    "Keep the updater window open while the dashboard restarts. "
    "Your current browser tab will refresh when it is ready; if no tab is open, a new one will open."
)
_desktop_restart = WindowsDesktopRestart(
    port=int(_desktop_port_value) if _desktop_port_value.isdecimal() else None,
)
_desktop_updates = DesktopUpdateApplication(
    gateway=GitHubDesktopUpdateService(),
    jobs=LocalDesktopUpdateJobs(),
    restart=_desktop_restart,
    current_version=APP_VERSION,
    target_executable=sys.executable,
    enabled=bool(getattr(sys, "frozen", False) and os.name == "nt"),
    prepare_download=prepare_desktop_update,
)
_desktop_check_lock = threading.Lock()
_desktop_check = {"started": False, "finished": False, "version": None, "failed": False}


def _check_desktop_update_in_background() -> None:
    failed = False
    try:
        update = _desktop_updates.check_for_update()
        version = update.get("version") if update else None
    except Exception:
        version = None
        failed = True
    with _desktop_check_lock:
        _desktop_check.update(finished=True, version=version, failed=failed)


def _desktop_download_state(job_id: str, version: str) -> dict:
    progress = _desktop_updates.poll_download(job_id)
    status = progress.get("status")
    if status == "failed":
        return {
            "status": "failed",
            "failure_stage": progress.get("stage", "download"),
            "message": progress.get("message"),
            "job_id": job_id,
            "version": version,
        }
    if status not in {"downloading", "verifying", "preparing", "ready"}:
        return {
            "status": "failed",
            "failure_stage": "download",
            "message": progress.get("message") or "The update is no longer available. Check for updates again.",
            "job_id": job_id,
            "version": version,
        }
    return {
        "status": status,
        "job_id": job_id,
        "version": version,
        "downloaded": progress.get("downloaded", 0),
        "total": progress.get("total", 0),
    }


def _format_download_size(value: int) -> str:
    amount = max(0, int(value))
    if amount < 1024 * 1024:
        return f"{amount / 1024:.0f} KB"
    return f"{amount / (1024 * 1024):.1f} MB"


@app.callback(
    Output("desktop-update-action", "data"),
    Input("desktop-update-download", "n_clicks", allow_optional=True),
    Input("desktop-update-later", "n_clicks", allow_optional=True),
    Input("desktop-update-restart", "n_clicks", allow_optional=True),
    Input("desktop-update-install-later", "n_clicks", allow_optional=True),
    State("desktop-update-action", "data"),
    prevent_initial_call=True,
)
def capture_desktop_update_action(_download_clicks, _later_clicks, _restart_clicks, _install_later_clicks, action_state):
    action_by_component = {
        "desktop-update-download": "download",
        "desktop-update-later": "later",
        "desktop-update-restart": "restart",
        "desktop-update-install-later": "install-later",
    }
    action = action_by_component.get(ctx.triggered_id)
    if action is None:
        return no_update
    previous_sequence = (action_state or {}).get("sequence", 0)
    return {"action": action, "sequence": previous_sequence + 1}


@app.callback(
    Output("desktop-update-slot", "children"),
    Output("desktop-update-state", "data"),
    Input("desktop-update-tick", "n_intervals"),
    Input("desktop-update-action", "data"),
    State("desktop-update-state", "data"),
    prevent_initial_call=False,
)
def render_desktop_update(_ticks, action_state, state):
    if not _desktop_updates.enabled:
        return [], {"status": "idle"}
    state = state or {"status": "idle"}
    triggered = ctx.triggered_id
    if triggered == "desktop-update-tick" and _ticks:
        with _desktop_check_lock:
            start_check = not _desktop_check["started"]
            if start_check:
                _desktop_check["started"] = True
            check_finished = _desktop_check["finished"]
            update_version = _desktop_check["version"]
            check_failed = _desktop_check["failed"]
        if start_check:
            threading.Thread(target=_check_desktop_update_in_background, daemon=True).start()
        if state.get("status") in {"idle", "checking"}:
            if check_finished and update_version:
                state = {"status": "available", "version": update_version}
            elif check_finished and check_failed:
                state = {"status": "check-failed"}
            elif check_finished:
                state = {"status": "idle"}
            else:
                state = {"status": "checking"}
        elif state.get("status") in {"downloading", "verifying", "preparing"}:
            state = _desktop_download_state(state["job_id"], state.get("version", ""))
    elif triggered == "desktop-update-action" and (action_state or {}).get("action") == "download":
        if state.get("status") not in {"available", "failed"}:
            return no_update, no_update
        try:
            job_id = _desktop_updates.start_download()
            state = _desktop_download_state(job_id, state.get("version", ""))
        except Exception:
            state = {"status": "failed", "failure_stage": "download",
                     "message": "We could not start the update download. Try again later."}
    elif triggered == "desktop-update-action" and (action_state or {}).get("action") in {"later", "install-later"}:
        state = {"status": "dismissed"}
    elif triggered == "desktop-update-action" and (action_state or {}).get("action") == "restart":
        try:
            _desktop_updates.install(state["job_id"])
            return build_update_banner(
                "Restarting the dashboard",
                DESKTOP_RESTART_MESSAGE,
                [], status="restarting", version=state.get("version"),
            ), {"status": "restarting", "version": state.get("version")}
        except Exception:
            state = {
                "status": "failed",
                "failure_stage": "install",
                "message": "We could not restart the update. Your current dashboard is still available.",
                "job_id": state.get("job_id"),
                "version": state.get("version"),
            }

    status = state.get("status")
    if status == "checking":
        banner = build_update_banner(
            "Checking for an update", "You can continue using the dashboard while we check.",
            [build_progress_region("Checking for updates", value=None, element_id="desktop-update-check")],
        )
    elif status == "available":
        banner = build_update_banner(
            "Update available", f"Version {state.get('version', '')} is available. Download it now; you can keep using the dashboard while it downloads.",
            build_action_group([build_primary_button("Download update", element_id="desktop-update-download"),
                                build_secondary_button("Remind me later", element_id="desktop-update-later")]),
        )
    elif status == "downloading":
        downloaded = max(0, int(state.get("downloaded", 0)))
        total = max(0, int(state.get("total", 0)))
        percentage = min(100, round(100 * downloaded / total)) if total else None
        if total:
            download_message = (
                f"{_format_download_size(downloaded)} of "
                f"{_format_download_size(total)} downloaded. You can continue using the dashboard."
            )
        else:
            download_message = "The download is starting. You can continue using the dashboard."
        banner = build_update_banner(
            "Downloading update", download_message,
            [build_progress_region(
                "Download progress",
                value=percentage,
                element_id="desktop-update-progress",
            )],
        )
    elif status == "verifying":
        banner = build_update_banner(
            "Checking the downloaded files",
            "The download is complete. We’re verifying the files before enabling restart.",
            [build_progress_region("Verifying downloaded files", value=None, element_id="desktop-update-verification")],
        )
    elif status == "preparing":
        banner = build_update_banner(
            "Checking the update",
            "The download is verified. We’re checking that the new dashboard starts before restart becomes available.",
            [build_progress_region("Checking the new version", value=None, element_id="desktop-update-preparation")],
        )
    elif status == "ready":
        banner = build_update_banner(
            "Update ready", f"Version {state.get('version', '')} has downloaded and passed its checks. Restart the dashboard to start using it. Any work in progress will be interrupted.",
            build_action_group([build_primary_button("Restart dashboard", element_id="desktop-update-restart"),
                                build_secondary_button("Restart later", element_id="desktop-update-install-later")]),
        )
    elif status == "failed":
        if state.get("failure_stage") == "install":
            failed_actions = build_action_group([
                build_primary_button("Restart dashboard", element_id="desktop-update-restart"),
                build_secondary_button("Restart later", element_id="desktop-update-install-later"),
            ])
        else:
            failed_actions = build_action_group([
                build_primary_button("Try again", element_id="desktop-update-download"),
                build_secondary_button("Remind me later", element_id="desktop-update-later"),
            ])
        failure_stage = state.get("failure_stage")
        banner = build_update_banner(
            "Update could not be restarted" if failure_stage == "install" else (
                "Update did not pass its checks" if failure_stage == "preparation" else "Update could not be downloaded"
            ),
            state.get("message", "Your current version is still available."),
            failed_actions,
        )
    elif status == "check-failed":
        banner = build_update_banner(
            "Could not check for an update",
            "You can continue using the dashboard. Check again the next time you start it.",
            [],
        )
    elif status == "restarting":
        banner = build_update_banner(
            "Restarting the dashboard",
            DESKTOP_RESTART_MESSAGE,
            [], status="restarting", version=state.get("version"),
        )
    else:
        banner = []
    return banner, state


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
                version=APP_VERSION,
            ),
            {},
        )

    if pathname and (pathname == "/admin" or pathname.startswith("/admin/")):
        principal = current_principal()
        if principal is None:
            requested_path = safe_local_path(
                f"{pathname.rstrip('/')}{search or ''}",
                "/admin/submissions",
            )
            return (
                "govuk-service-navigation",
                build_service_navigation([], class_name="govuk-service-navigation"),
                build_phase(),
                [],
                build_sign_in_page(identity_service.sign_in_options(), next_path=requested_path),
                build_service_footer(
                    help_href=f"{FLOW_PREVIEW_PATH}/help",
                    report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                    version=APP_VERSION,
                ),
                {},
            )
        if principal.role != "admin":
            content = html.Div([
                html.H1("You cannot manage submissions", className="govuk-heading-xl"),
                html.P("You need an administrator account to use this part of the service.", className="govuk-body"),
            ])
        else:
            content = render_admin_page(admin_management, principal, pathname.rstrip("/"), search or "")
        nav_items = [{"label": "Manage submissions", "path": "/admin/submissions"}]
        return (
            "govuk-service-navigation",
            build_service_navigation(nav_items, active_path="/admin/submissions", class_name="govuk-service-navigation"),
            build_phase(feedback_href=f"{FLOW_PREVIEW_PATH}/help", feedback_text="get help with the service"),
            build_admin_context(),
            content,
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                version=APP_VERSION,
            ),
            {},
        )

    if pathname and pathname.rstrip("/") == "/developer/logs":
        principal = current_principal()
        if APP_ENV != "local" and principal is None:
            return (
                "govuk-service-navigation",
                build_service_navigation([], class_name="govuk-service-navigation"),
                build_phase(),
                [],
                build_sign_in_page(
                    identity_service.sign_in_options(),
                    next_path=safe_local_path(f"/developer/logs{search or ''}", "/developer/logs"),
                ),
                build_service_footer(
                    help_href=f"{FLOW_PREVIEW_PATH}/help",
                    report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                    version=APP_VERSION,
                ),
                {},
            )
        actor_role = "admin" if APP_ENV == "local" else principal.role
        if actor_role != "admin":
            content = html.Div([
                html.H1("You cannot view activity logs", className="govuk-heading-xl"),
                html.P("You need an administrator account to use this part of the service.", className="govuk-body"),
                dcc.Link("Return to the home page", href="/", className="govuk-link"),
            ])
        else:
            query = parse_qs((search or "").lstrip("?"))
            try:
                requested_page = int((query.get("page") or ["1"])[0])
            except (TypeError, ValueError):
                requested_page = 1
            requested_range = (query.get("range") or ["7d"])[0]
            log_page = audit_log_application.list_events(
                actor_role=actor_role,
                page=requested_page,
                range_key=requested_range,
            )
            content = build_audit_logs_page(log_page)
        return (
            "govuk-service-navigation",
            build_service_navigation([], class_name="govuk-service-navigation"),
            build_phase(feedback_href=f"{FLOW_PREVIEW_PATH}/help", feedback_text="get help with the service"),
            [],
            content,
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                version=APP_VERSION,
            ),
            {},
        )

    normalized_path = pathname.rstrip("/") if pathname else ""
    is_public_flow_route = normalized_path == PUBLIC_FLOW_PATH or normalized_path.startswith(f"{PUBLIC_FLOW_PATH}/")
    is_basic_validation_route = normalized_path == "/basic-validation"
    if is_basic_validation_route and APP_ENV != "local":
        return (
            "govuk-service-navigation",
            build_service_navigation([], class_name="govuk-service-navigation"),
            build_phase(),
            [],
            html.Div(
                [
                    html.H1("Page not found", className="govuk-heading-xl"),
                    html.P("This page is only available when running the service locally.", className="govuk-body"),
                ]
            ),
            build_footer(),
            {},
        )
    if (is_public_flow_route or is_basic_validation_route) and not current_principal():
        requested_path = safe_local_path(pathname.rstrip("/"), "/public-flow/start")
        if is_basic_validation_route:
            requested_path = "/basic-validation"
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
                version=APP_VERSION,
            ),
            {},
        )
    if is_public_flow_route:
        context = FlowContext.from_dict(flow_context_data)
        if normalized_path == PUBLIC_FLOW_NEW_SUBMISSION_PATH:
            context = FlowContext()
        principal = current_principal()
        company_access = lambda submission_id, company_id, email: managed_public_flow.can_access_configured_company(
            current_session_scope(), submission_id, company_id, email
        )
        has_access = can_access_context(context, principal, company_access)
        if has_access and principal is not None:
            try:
                context = managed_public_flow.refresh_context_submission(
                    context,
                    current_session_scope(),
                    submitter_email=principal.email,
                    administrator=principal.role == "admin",
                )
            except LookupError:
                has_access = False
        if not has_access:
            return (
                "govuk-service-navigation",
                build_service_navigation([], class_name="govuk-service-navigation"),
                build_phase(feedback_href=f"{FLOW_PREVIEW_PATH}/help", feedback_text="get help with the service"),
                [],
                html.Div(
                    [
                        html.H1("You cannot access this test submission", className="govuk-heading-xl"),
                        html.P("You need an administrator account to use this configured company.", className="govuk-body"),
                        dcc.Link("Return to the start page", href="/", className="govuk-link"),
                    ]
                ),
                build_service_footer(
                    help_href=f"{FLOW_PREVIEW_PATH}/help",
                    report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
                    version=APP_VERSION,
                ),
                {},
            )
        screen = screen_for_context(context, pathname)
        validation_result = None
        if context.validation_job_id and context.state in {
            FlowState.SUCCEEDED,
            FlowState.NEEDS_CHANGES,
        }:
            validation_result = managed_public_flow.get_validation_result(
                current_session_scope(), context.validation_job_id
            )
            validation_result = validation_result.to_dict() if validation_result else None
        return (
            "govuk-service-navigation",
            build_service_navigation([], class_name="govuk-service-navigation"),
            build_phase(feedback_href=f"{FLOW_PREVIEW_PATH}/help", feedback_text="get help with the service"),
            [],
            build_public_flow_page(screen, context, validation_result),
            build_service_footer(
                help_href=f"{FLOW_PREVIEW_PATH}/help",
                report_href=f"{FLOW_PREVIEW_PATH}/report-problem",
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
            {"label": "Test submission", "path": PUBLIC_FLOW_NEW_SUBMISSION_PATH},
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
                version=APP_VERSION,
            ),
            {},
        )

    page = get_page_by_path(pathname, local_mode=APP_ENV == "local")
    navigation_pages = get_navigation_pages() if page.get("nav") else []
    principal = current_principal()
    if page["path"] == "/" and principal and principal.role == "admin":
        page["content"] = build_home_content(local_mode=APP_ENV == "local", show_audit_logs=True)
    if principal and principal.role == "admin" and page.get("nav"):
        navigation_pages = [*navigation_pages, {"label": "Manage submissions", "path": "/admin/submissions"}]
    nav_children = build_service_navigation(
        navigation_pages,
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
    # Do not expose the interactive Werkzeug debugger from the local service.
    app.run(debug=False, use_reloader=False, dev_tools_ui=False)
