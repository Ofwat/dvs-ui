from typing import Iterable, Mapping

from dash import html


DEFAULT_NAV_ITEMS = [
    {
        "page_id": "overview",
        "label": "Navigation item 1",
        "href": "#nav-1",
        "title": "Overview",
    },
    {
        "page_id": "details",
        "label": "Navigation item 2",
        "href": "#nav-2",
        "title": "Details",
    },
    {
        "page_id": "data",
        "label": "Navigation item 3",
        "href": "#nav-3",
        "title": "Data",
    },
]


def _build_nav_item(item: Mapping[str, str], selected_page: str | None) -> html.Li:
    is_selected = selected_page == item["page_id"]
    classes = ["govuk-tabs__list-item"]
    if is_selected:
        classes.append("govuk-tabs__list-item--selected")

    return html.Li(
        className=" ".join(classes),
        children=[
            html.Button(
                item["label"],
                id={"type": "service-nav-item", "page": item["page_id"]},
                n_clicks=0,
                className="govuk-tabs__tab",
                **{
                    "data-href": item.get("href", "#"),
                    "title": item.get("title", ""),
                },
            )
        ],
    )


def build_service_navigation(
    items: Iterable[Mapping[str, str]] | None = None,
    selected_page: str | None = None,
    container_class: str = "govuk-width-container",
    nav_class: str = "govuk-tabs",
    tabs_list_class: str = "govuk-tabs__list",
) -> html.Nav:
    nav_items = list(items or DEFAULT_NAV_ITEMS)
    if selected_page is None and nav_items:
        selected_page = nav_items[0]["page_id"]

    return html.Nav(
        className=f"app-service-navigation {nav_class}",
        children=[
            html.Div(
                className=container_class,
                children=[
                    html.Ul(
                        className=tabs_list_class,
                        children=[_build_nav_item(item, selected_page) for item in nav_items],
                    )
                ],
            )
        ],
    )

