from pathlib import Path
import sys

import os

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import dash
from dash import Input, Output, dcc, html

from components.service_navigation import build_service_navigation
from components.header import build_auth_widget, build_header
from components.footer import build_footer
from components.phase import build_phase
from pages import DEFAULT_PAGE, get_navigation_pages, get_page_by_path
from pages.data_validation_service import register_workbook_validation_callbacks
from pages.dimension_loader_service import register_dimension_loader_callbacks
from pages.interim_solution_service import register_interim_solution_callbacks
from online_auth import check_token_access, clear_authentication_state, get_current_auth_identity
from template_utils import build_index_string
from env_utils import load_env


load_env()
app = dash.Dash(__name__, suppress_callback_exceptions=True)
app.server.secret_key = os.getenv("DASH_SECRET_KEY", "replace-me-with-strong-secret")
app.server.config.update(
    SESSION_COOKIE_SAMESITE="None",
    SESSION_COOKIE_SECURE=False,
)
app.index_string = build_index_string()

initial_nav_items = get_navigation_pages()
initial_page = DEFAULT_PAGE

app.layout = html.Div(
    className="refactor-app",
    children=[
        dcc.Location(id="url", refresh=False),
        build_header(build_auth_widget(get_current_auth_identity())),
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
                    ),
                ),
            ],
        ),
        html.Div(id="phase-banner-slot", children=build_phase() if initial_page["show_phase"] else None),
        html.Div(id="masthead-slot", children=initial_page["masthead"]),
        html.Main(
            id="main-content",
            className="govuk-width-container app-width-container",
            children=initial_page["content"],
        ),
        build_footer(),
    ],
)

register_workbook_validation_callbacks(app)
register_dimension_loader_callbacks(app)
register_interim_solution_callbacks(app)


@app.callback(
    Output("auth-widget", "children"),
    Input("url", "pathname"),
    Input("auth-login-button", "n_clicks", allow_optional=True),
    Input("auth-logout-button", "n_clicks", allow_optional=True),
)
def render_auth_widget(_pathname: str | None, _login_clicks: int | None, _logout_clicks: int | None):
    triggered_id = dash.callback_context.triggered_id
    if triggered_id == "auth-login-button":
        success, payload = check_token_access(force=True)
        if not success:
            return build_auth_widget(
                {
                    "signed_in": False,
                    "status_message": f"Sign in failed: {payload}",
                }
            )
    elif triggered_id == "auth-logout-button":
        clear_authentication_state()

    return build_auth_widget(get_current_auth_identity())


@app.callback(
    Output("service-navigation-wrapper", "className"),
    Output("service-navigation", "children"),
    Output("phase-banner-slot", "children"),
    Output("masthead-slot", "children"),
    Output("main-content", "children"),
    Input("url", "pathname"),
    Input("url", "search"),
)
def render_page(pathname: str | None, search: str | None):
    page = get_page_by_path(pathname)
    nav_children = build_service_navigation(
        get_navigation_pages(),
        active_path=page["path"],
        class_name=page["nav_class"],
    )
    return (
        page["nav_class"],
        nav_children,
        build_phase() if page["show_phase"] else None,
        page["masthead"],
        page["content"],
    )

if __name__ == "__main__":
    app.run(debug=True)
