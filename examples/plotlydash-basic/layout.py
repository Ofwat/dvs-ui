from dash import dcc, html

from components import (
    DEFAULT_NAV_ITEMS,
    build_footer,
    build_header,
    build_phase_banner,
)

DEFAULT_SELECTED_PAGE = DEFAULT_NAV_ITEMS[0]["page_id"]


def build_layout() -> html.Div:
    """Return the page layout assembled from GOV.UK components."""

    return html.Div(
        className="app-page",
        children=[
            build_header(),
            dcc.Store(id="service-nav-state", data=DEFAULT_SELECTED_PAGE),
            html.Div(id="service-navigation-placeholder"),
            build_phase_banner(),
            html.Div(id="page-content", className="app-page__content"),
            build_footer(),
        ],
    )

