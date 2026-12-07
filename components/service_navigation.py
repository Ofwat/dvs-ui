from __future__ import annotations

from dash import html

from .header import build_auth_widget


def _normalize_path(path: str | None) -> str:
    if not path:
        return "/"
    trimmed = path.rstrip("/")
    return trimmed if trimmed else "/"


def _build_nav_item(page: dict, active_path: str):
    is_active = _normalize_path(page["path"]) == active_path
    classes = "govuk-service-navigation__item"
    if is_active:
        classes += " govuk-service-navigation__item--active"

    link_children = (
        html.Strong(
            className="govuk-service-navigation__active-fallback",
            children=page["label"],
        )
        if is_active
        else page["label"]
    )

    return html.Li(
        className=classes,
        children=html.A(
            href=page["path"],
            className="govuk-service-navigation__link",
            children=link_children,
            **{"aria-current": "page" if is_active else None},
        ),
    )


def build_service_navigation(
    nav_items: list[dict],
    active_path: str = "/",
    class_name: str = "govuk-service-navigation",
    auth_widget=None,
):
    normalized = _normalize_path(active_path)
    auth_widget = auth_widget if auth_widget is not None else build_auth_widget()
    navigation = (
        html.Nav(
            **{"aria-label": "Menu"},
            className="govuk-service-navigation__wrapper",
            children=[
                html.Button(
                    type="button",
                    className="govuk-service-navigation__toggle govuk-js-service-navigation-toggle",
                    hidden=True,
                    **{
                        "aria-expanded": "false",
                        "aria-controls": "navigation",
                        "aria-hidden": "true",
                    },
                    children="Menu",
                ),
                html.Ul(
                    className="govuk-service-navigation__list",
                    id="navigation",
                    children=[_build_nav_item(page, normalized) for page in nav_items],
                ),
            ],
        )
        if nav_items
        else None
    )

    return html.Section(
        className=class_name,
        **{
            "aria-label": "Service information",
            "data-module": "govuk-service-navigation",
        },
        children=html.Div(
            className="govuk-width-container govuk-service-navigation__inlining-container",
            children=[
                html.Div(
                    className="govuk-service-navigation__container",
                    children=navigation,
                ),
                html.Div(auth_widget, id="auth-widget"),
            ],
        ),
    )
