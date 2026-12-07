import dash
from dash import ctx, html
from dash.dependencies import ALL, Input, Output
from gov_uk_dashboards.template import read_template

from components import DEFAULT_NAV_ITEMS, build_service_navigation
from layout import build_layout

PAGE_TEXTS = {
    "overview": "Overview content goes here",
    "details": "Details content goes here",
    "data": "Data content goes here",
}

app = dash.Dash(__name__, suppress_callback_exceptions=True)
raw_template = read_template()
rebranded_marker = 'class="govuk-template govuk-template--rebranded"'
if rebranded_marker in raw_template:
    raw_template = raw_template.replace(
        rebranded_marker,
        'class="govuk-template govuk-template--rebranded app-example-page__wrapper"',
        1,
    )
else:
    raw_template = raw_template.replace(
        'class="govuk-template"',
        'class="govuk-template govuk-template--rebranded app-example-page__wrapper"',
        1,
    )
app.index_string = raw_template

app.layout = build_layout()


def _build_page_content(page_id: str) -> html.Div:
    return html.Div(
        className="app-content",
        children=[
            html.H1(PAGE_TEXTS.get(page_id, "Content coming soon")),
            html.P("Select another navigation item to update this section."),
        ],
    )


@app.callback(
    Output("service-navigation-placeholder", "children"),
    Input("service-nav-state", "data"),
)
def render_navigation(active_page: str) -> html.Nav:
    return build_service_navigation(
        items=DEFAULT_NAV_ITEMS, selected_page=active_page
    )


@app.callback(
    Output("service-nav-state", "data"),
    Input({"type": "service-nav-item", "page": ALL}, "n_clicks"),
    prevent_initial_call=True,
)
def update_active_page(n_clicks) -> str | dash.no_update:
    triggered_id = ctx.triggered_id
    if not triggered_id:
        return dash.no_update
    return triggered_id["page"]


@app.callback(
    Output("page-content", "children"),
    Input("service-nav-state", "data"),
)
def render_page_content(active_page: str) -> html.Div:
    return _build_page_content(active_page)


if __name__ == "__main__":
    app.run(debug=True)

