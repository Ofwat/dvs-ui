"""GOV.UK-styled components used by the Validation Service flow."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from collections.abc import Sequence
from math import ceil

from dash import ALL, MATCH, Input, Output, State, ctx, dcc, html
from dash.exceptions import PreventUpdate
import dash_svg as svg

from .choices import build_govuk_choice_markup
from .footer import FooterLink, build_footer

SOURCE_CODE_URL = "https://github.com/Ofwat/dvs-ui"
_MAX_PAGINATED_TABLE_ROWS = 400_000
_MAX_PAGINATED_TABLE_COLUMNS = 50
_MAX_PAGINATION_PAGE_SIZE = 100

def _described_by(*ids: str | None) -> str | None:
    value = " ".join(item for item in ids if item)
    return value or None


def has_positive_click_count(click_counts: Sequence[object] | None) -> bool:
    """Return whether a Dash click-count input contains a positive count."""
    return any(
        isinstance(count, (int, float)) and count > 0
        for count in (click_counts or ())
    )


def _accepted_extension_hint(accept: str, hint: str | None) -> str | None:
    extensions = [
        item.strip()
        for item in accept.split(",")
        if item.strip().startswith(".")
    ]
    if not extensions or all(extension.casefold() in (hint or "").casefold() for extension in extensions):
        return None
    noun = "extension" if len(extensions) == 1 else "extensions"
    return f"Accepted file {noun}: {', '.join(extensions)}."


def _error_message(message: str | None, element_id: str):
    if not message:
        return None
    return html.P(
        [html.Span("Error: ", className="govuk-visually-hidden"), message],
        id=f"{element_id}-error",
        className="govuk-error-message",
    )


def build_page_heading(title: str, intro: str | None = None, hint: str | None = None):
    children = []
    if intro:
        children.append(html.P(intro, className="govuk-caption-xl"))
    children.append(html.H1(title, className="govuk-heading-xl"))
    if hint:
        children.append(html.P(hint, className="govuk-body"))
    return html.Div(children, className="app-page-heading")


def build_page_section(title: str, children, *, element_id: str | None = None):
    """Group a page section with a consistent GOV.UK heading and vertical rhythm."""
    props = {"id": element_id} if element_id else {}
    return html.Section(
        [html.H2(title, className="govuk-heading-l"), *children],
        className="govuk-!-margin-bottom-8",
        **props,
    )


def build_page_grid(children):
    """Place a page's content in the full-width column of the GOV.UK grid."""
    return html.Div(
        html.Div(children, className="govuk-grid-column-full"),
        className="govuk-grid-row",
    )


def _build_pagination_direction(
    label: str,
    href: str,
    direction: str,
    label_text: str | None = None,
    *,
    component_id: str | None = None,
    target_page: int | None = None,
):
    is_previous = direction == "prev"
    title = html.Span(
        [label, html.Span(" page", className="govuk-visually-hidden")],
        className="govuk-pagination__link-title",
    )
    link_children = [
        svg.Svg(
            svg.Path(d=(
                "m6.5938-0.0078125-6.7266 6.7266 6.7441 6.4062 1.377-1.449-4.1856-3.9768h12.896v-2h-12.984l4.2931-4.293-1.414-1.414z"
                if is_previous
                else "m8.107-0.0078125-1.4136 1.414 4.2926 4.293h-12.986v2h12.896l-4.1855 3.9766 1.377 1.4492 6.7441-6.4062-6.7246-6.7266z"
            )),
            className=f"govuk-pagination__icon govuk-pagination__icon--{direction}",
            xmlns="http://www.w3.org/2000/svg",
            height="13",
            width="15",
            viewBox="0 0 15 13",
            **{"aria-hidden": "true"},
        ),
        title,
    ]
    if not is_previous:
        link_children.reverse()
    if label_text:
        link_children.extend(
            [
                html.Span(":", className="govuk-visually-hidden"),
                html.Span(label_text, className="govuk-pagination__link-label"),
            ]
        )
    anchor_props = {"href": href}
    if component_id and target_page is not None:
        anchor_props.update(
            {
                "id": {
                    "type": "shared-pagination-link",
                    "index": component_id,
                    "page": target_page,
                },
                "n_clicks": 0,
            }
        )
    return html.Div(
        html.A(
            link_children,
            **anchor_props,
            rel=direction,
            className="govuk-link govuk-pagination__link app-preserve-scroll-link",
        ),
        className=f"govuk-pagination__{direction}",
    )


def build_pagination(
    items: Sequence[dict],
    *,
    previous: dict | None = None,
    next: dict | None = None,
    aria_label: str = "Pagination",
    component_id: str | None = None,
):
    """Build the GOV.UK numbered pagination component for lists of similar items."""
    numbered_items = [item for item in items if not item.get("ellipsis")]
    has_previous = bool(previous and previous.get("href"))
    has_next = bool(next and next.get("href"))
    if len(numbered_items) <= 1 and not has_previous and not has_next:
        return None

    children = []
    if has_previous:
        children.append(
            _build_pagination_direction(
                "Previous",
                previous["href"],
                "prev",
                previous.get("label_text"),
                component_id=component_id,
                target_page=previous.get("page"),
            )
        )

    page_items = []
    for item in items:
        if item.get("ellipsis"):
            page_items.append(
                html.Li("…", className="govuk-pagination__item govuk-pagination__item--ellipsis")
            )
            continue

        number = item["number"]
        is_current = bool(item.get("current"))
        item_class = "govuk-pagination__item"
        link_props = {"href": item["href"]}
        if component_id and not is_current:
            link_props.update(
                {
                    "id": {
                        "type": "shared-pagination-link",
                        "index": component_id,
                        "page": number,
                    },
                    "n_clicks": 0,
                }
            )
        if is_current:
            item_class += " govuk-pagination__item--current"
            link_props["aria-current"] = "page"
        page_items.append(
            html.Li(
                html.A(
                    str(number),
                    className="govuk-link govuk-pagination__link app-preserve-scroll-link",
                    **{"aria-label": f"Page {number}", **link_props},
                ),
                className=item_class,
            )
        )

    if page_items:
        children.append(html.Ul(page_items, className="govuk-pagination__list"))
    if has_next:
        children.append(
            _build_pagination_direction(
                "Next",
                next["href"],
                "next",
                next.get("label_text"),
                component_id=component_id,
                target_page=next.get("page"),
            )
        )
    return html.Nav(children, className="govuk-pagination", **{"aria-label": aria_label})


def build_paginated_data_table(
    headers: list[str],
    rows: list[list[str]],
    *,
    caption: str,
    component_id: str,
    page_size: int = 10,
    first_column_is_row_header: bool = False,
):
    """Build a shared data table that adds GOV.UK pagination above its row limit."""
    if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1:
        raise ValueError("page_size must be a positive integer")
    if page_size > _MAX_PAGINATION_PAGE_SIZE:
        raise ValueError("page_size must not exceed the shared pagination limit")
    if (
        not isinstance(headers, list)
        or not headers
        or len(headers) > _MAX_PAGINATED_TABLE_COLUMNS
        or any(not isinstance(header, str) for header in headers)
        or not isinstance(rows, list)
    ):
        raise ValueError("Invalid paginated table data")
    if len(rows) > _MAX_PAGINATED_TABLE_ROWS:
        raise ValueError("The table contains too many rows to paginate safely")
    if len(rows) <= page_size:
        return build_data_table(
            headers,
            rows,
            caption=caption,
            first_column_is_row_header=first_column_is_row_header,
        )

    state = {
        "headers": headers,
        "rows": rows,
        "caption": caption,
        "page_size": page_size,
        "page": 1,
        "first_column_is_row_header": first_column_is_row_header,
    }
    state_id = {"type": "shared-paginated-table-state", "index": component_id}
    table_id = {"type": "shared-paginated-table-content", "index": component_id}
    pagination_id = {"type": "shared-paginated-table-navigation", "index": component_id}
    _, table, pagination = render_paginated_table_page(state, 1, component_id)
    return html.Div(
        [
            dcc.Store(id=state_id, data=state, storage_type="memory"),
            html.Div(table, id=table_id),
            html.Div(pagination, id=pagination_id),
        ],
        id=component_id,
    )


def render_paginated_table_page(state: dict, requested_page: int, component_id: str):
    """Return a bounded table page and its GOV.UK navigation from serializable state."""
    if not isinstance(state, dict):
        raise ValueError("Invalid pagination state")
    headers = state.get("headers")
    rows = state.get("rows")
    page_size = state.get("page_size")
    caption = state.get("caption")
    row_header = state.get("first_column_is_row_header")
    if (
        not isinstance(headers, list)
        or not headers
        or len(headers) > _MAX_PAGINATED_TABLE_COLUMNS
        or any(not isinstance(header, str) for header in headers)
        or not isinstance(rows, list)
        or len(rows) > _MAX_PAGINATED_TABLE_ROWS
        or isinstance(page_size, bool)
        or not isinstance(page_size, int)
        or not 1 <= page_size <= _MAX_PAGINATION_PAGE_SIZE
        or not isinstance(caption, str)
        or len(caption) > 500
        or not isinstance(row_header, bool)
        or not isinstance(component_id, str)
        or not component_id
        or len(component_id) > 128
        or isinstance(requested_page, bool)
        or not isinstance(requested_page, int)
    ):
        raise ValueError("Invalid pagination state")
    page_count = max(1, ceil(len(rows) / page_size))
    page = max(1, min(requested_page, page_count))
    start = (page - 1) * page_size
    page_rows = rows[start : start + page_size]
    if any(
        not isinstance(row, list)
        or len(row) != len(headers)
        or any(not isinstance(value, str) for value in row)
        for row in page_rows
    ):
        raise ValueError("Invalid pagination rows")
    table = build_data_table(
        headers,
        page_rows,
        caption=caption,
        first_column_is_row_header=row_header,
    )
    pagination = build_pagination(
        _pagination_items(page, page_count, href=f"#{component_id}"),
        previous={"href": f"#{component_id}", "page": page - 1} if page > 1 else None,
        next={"href": f"#{component_id}", "page": page + 1} if page < page_count else None,
        component_id=component_id,
    )
    updated_state = {
        "headers": headers,
        "rows": rows,
        "caption": caption,
        "page_size": page_size,
        "page": page,
        "first_column_is_row_header": row_header,
    }
    return updated_state, table, pagination


def _pagination_items(current_page: int, page_count: int, *, href: str = "#"):
    if page_count <= 7:
        numbers = list(range(1, page_count + 1))
    elif current_page <= 4:
        numbers = [1, 2, 3, 4, 5, None, page_count]
    elif current_page >= page_count - 3:
        numbers = [1, None, *range(page_count - 4, page_count + 1)]
    else:
        numbers = [1, None, current_page - 1, current_page, current_page + 1, None, page_count]
    return [
        {"ellipsis": True}
        if number is None
        else {
            "number": number,
            "href": href,
            "current": number == current_page,
        }
        for number in numbers
    ]


def register_pagination_callbacks(app) -> None:
    """Register shared page navigation for every paginated table in the app."""

    @app.callback(
        Output({"type": "shared-paginated-table-content", "index": MATCH}, "children"),
        Output({"type": "shared-paginated-table-navigation", "index": MATCH}, "children"),
        Output({"type": "shared-paginated-table-state", "index": MATCH}, "data"),
        Input({"type": "shared-pagination-link", "index": MATCH, "page": ALL}, "n_clicks"),
        State({"type": "shared-paginated-table-state", "index": MATCH}, "data"),
        prevent_initial_call=True,
    )
    def change_paginated_table_page(_clicks, state):
        triggered_id = ctx.triggered_id
        if (
            not isinstance(triggered_id, dict)
            or not state
            or not has_positive_click_count(_clicks)
        ):
            raise PreventUpdate
        try:
            requested_page = int(triggered_id["page"])
        except (KeyError, TypeError, ValueError):
            raise PreventUpdate from None
        try:
            updated_state, table, pagination = render_paginated_table_page(
                state,
                requested_page,
                triggered_id["index"],
            )
        except (KeyError, TypeError, ValueError):
            raise PreventUpdate from None
        return table, pagination, updated_state


def build_action_group(children, *, element_id: str | None = None, stacked: bool = False):
    """Lay out page actions consistently, wrapping them on narrow screens."""
    props = {"id": element_id} if element_id else {}
    class_name = "govuk-button-group" if stacked else "app-action-group"
    return html.Div(children, className=class_name, **props)


def build_text_input(
    element_id: str,
    label: str,
    *,
    value: str | None = None,
    hint: str | None = None,
    error: str | None = None,
    placeholder: str | None = None,
    input_type: str = "text",
    required: bool = False,
):
    hint_id = f"{element_id}-hint" if hint else None
    error_id = f"{element_id}-error" if error else None
    children = [
        html.Label(label, htmlFor=element_id, className="govuk-label"),
    ]
    if hint:
        children.append(html.Div(hint, id=hint_id, className="govuk-hint"))
    error_component = _error_message(error, element_id)
    if error_component:
        children.append(error_component)
    input_classes = "govuk-input govuk-!-width-two-thirds" + (
        " govuk-input--error" if error else ""
    )
    children.append(
        dcc.Input(
            id=element_id,
            type=input_type,
            value=value,
            placeholder=placeholder,
            required=required,
        )
    )
    return html.Div(
        children,
        className="govuk-form-group" + (" govuk-form-group--error" if error else ""),
        **{
            "data-govuk-control": element_id,
            "data-control-class": input_classes,
            "data-hint-id": hint_id,
            "data-error-id": error_id,
        },
    )


def build_textarea(
    element_id: str,
    label: str,
    *,
    value: str | None = None,
    hint: str | None = None,
    error: str | None = None,
    rows: int = 5,
):
    hint_id = f"{element_id}-hint" if hint else None
    error_id = f"{element_id}-error" if error else None
    children = [html.Label(label, htmlFor=element_id, className="govuk-label")]
    if hint:
        children.append(html.Div(hint, id=hint_id, className="govuk-hint"))
    error_component = _error_message(error, element_id)
    if error_component:
        children.append(error_component)
    children.append(
        html.Textarea(
            id=element_id,
            children=value,
            rows=rows,
            className="govuk-textarea" + (" govuk-textarea--error" if error else ""),
            **{
                "aria-describedby": _described_by(hint_id, error_id),
                "aria-invalid": "true" if error else None,
            },
        )
    )
    return html.Div(
        children,
        className="govuk-form-group" + (" govuk-form-group--error" if error else ""),
        **{
            "data-govuk-control": element_id,
            "data-hint-id": hint_id,
            "data-error-id": error_id,
        },
    )


def build_checkbox_group(
    legend: str,
    checkbox_id: str,
    options: list[dict[str, str]],
    *,
    value: list[str] | None = None,
    hint: str | None = None,
    error: str | None = None,
):
    hint_id = f"{checkbox_id}-hint" if hint else None
    error_id = f"{checkbox_id}-error" if error else None
    described_by = _described_by(hint_id, error_id)
    fieldset_children = [
        html.Legend(legend, className="govuk-fieldset__legend")
    ]
    if hint:
        fieldset_children.append(html.Div(hint, id=hint_id, className="govuk-hint"))
    error_component = _error_message(error, checkbox_id)
    if error_component:
        fieldset_children.append(error_component)
    fieldset_children.append(
        build_govuk_choice_markup(
            checkbox_id,
            options,
            set(value or []),
            choice_type="checkbox",
            hint_id=hint_id,
            error_id=error_id,
        )
    )
    return html.Div(
        [
            html.Fieldset(
                fieldset_children,
                className="govuk-fieldset",
                **{"aria-describedby": described_by},
            ),
            dcc.Store(
                id=checkbox_id,
                data=value or [],
                storage_type="memory",
            ),
            dcc.Store(id=f"{checkbox_id}-yaml", storage_type="memory"),
        ],
        className="govuk-form-group" + (" govuk-form-group--error" if error else ""),
    )


def build_select(
    element_id: str,
    label: str,
    options: list[dict[str, str]],
    *,
    value: str | None = None,
    placeholder: str = "Select an option",
    hint: str | None = None,
    error: str | None = None,
    store_id: str | None = None,
    name: str | None = None,
):
    hint_id = f"{element_id}-hint" if hint else None
    error_id = f"{element_id}-error" if error else None
    described_by = _described_by(hint_id, error_id)
    children = [
        html.Label(label, htmlFor=element_id, className="govuk-label"),
    ]
    if hint:
        children.append(html.Div(hint, id=hint_id, className="govuk-hint"))
    error_component = _error_message(error, element_id)
    if error_component:
        children.append(error_component)
    select_options = [html.Option(placeholder, value="", selected=not value)]
    select_options.extend(
        html.Option(
            option["label"],
            value=option["value"],
            selected=option["value"] == value,
        )
        for option in options
    )
    select_props = {
        "aria-describedby": described_by,
        "aria-invalid": "true" if error else None,
    }
    if name:
        select_props["name"] = name
    if store_id:
        select_props["data-govuk-select-state-id"] = store_id
        children.append(dcc.Store(id=store_id, data=value, storage_type="memory"))
    children.append(
        html.Select(
            id=element_id,
            children=select_options,
            className="govuk-select" + (" govuk-select--error" if error else ""),
            **select_props,
        )
    )
    return html.Div(children, className="govuk-form-group" + (" govuk-form-group--error" if error else ""))


def build_file_upload(
    label: str,
    upload_id,
    *,
    accept: str = ".xlsx",
    current_filename: str | None = None,
    hint: str | None = None,
    error: str | None = None,
    contents: str | None = None,
    filename: str | None = None,
):
    if isinstance(upload_id, str):
        label_id = f"{upload_id}-label"
    else:
        id_suffix = "-".join(
            str(upload_id[key]) for key in sorted(upload_id) if key != "type"
        ) or "item"
        label_id = f"{upload_id['type']}-label-{id_suffix}"
    input_id = f"{label_id}-input"
    extension_hint = _accepted_extension_hint(accept, hint)
    display_hint = " ".join(part for part in (hint, extension_hint) if part)
    hint_id = f"{label_id}-hint" if display_hint else None
    error_id = f"{label_id}-error"
    upload_error_store_id = f"{label_id}-upload-error"
    described_by = _described_by(hint_id, error_id if error else None)
    children = [html.Label(label, htmlFor=input_id, id=label_id, className="govuk-label")]
    if display_hint:
        children.append(html.Div(display_hint, id=hint_id, className="govuk-hint"))
    if current_filename:
        children.append(
            html.P(f"Current file: {current_filename}", className="govuk-body")
        )
    error_component = _error_message(error, label_id) or html.P(
        [],
        id=error_id,
        className="govuk-error-message",
        hidden=True,
    )
    children.append(error_component)
    children.append(
        dcc.Upload(
            id=upload_id,
            children=html.Span(),
            className="govuk-!-width-full",
            accept=accept,
            multiple=False,
            contents=contents,
            filename=filename,
        )
    )
    children[-1] = html.Div(
        children[-1],
        id=f"{label_id}-control",
        className="govuk-file-upload-wrapper",
        **{
            "data-module": "govuk-file-upload",
            "data-file-input-id": input_id,
            "data-hint-id": hint_id,
            "data-error-id": error_id,
            "data-upload-error-store-id": upload_error_store_id,
            "data-reset-count": 0,
        },
    )
    children.append(dcc.Store(id=upload_error_store_id, storage_type="memory"))
    return html.Div(children, className="govuk-form-group" + (" govuk-form-group--error" if error else ""))


def build_error_summary(
    title: str,
    errors: Sequence[dict[str, str]],
    element_id: str = "error-summary",
    *,
    hidden: bool = False,
):
    return html.Div(
        [
            html.Div(
                [
                    html.H2(title, className="govuk-error-summary__title"),
                    html.Div(
                        html.Ul(
                            [
                                html.Li(
                                    html.A(error["message"], href=f"#{error['field_id']}")
                                )
                                for error in errors
                            ],
                            className="govuk-list govuk-error-summary__list",
                        ),
                        className="govuk-error-summary__body",
                    ),
                ],
                role="alert",
            ),
        ],
        id=element_id,
        className="govuk-error-summary",
        hidden=hidden,
        **{
            "data-module": "govuk-error-summary",
            "data-disable-auto-focus": "true",
        },
    )


def build_notification_banner(title: str, message: str, *, kind: str = "success"):
    if kind not in {"success", "failure"}:
        raise ValueError("kind must be 'success' or 'failure'")
    return html.Div(
        [
            html.H2(
                title,
                id="notification-banner-title",
                className="govuk-notification-banner__title",
            ),
            html.Div(message, className="govuk-notification-banner__content"),
        ],
        className=(
            "govuk-notification-banner govuk-notification-banner--success"
            if kind == "success"
            else "govuk-notification-banner"
        ),
        role="alert",
        **{
            "aria-labelledby": "notification-banner-title",
            "data-module": "govuk-notification-banner",
            # Keep the live alert announcement without focusing a non-interactive banner.
            "data-disable-auto-focus": "true",
        },
    )


def build_update_banner(
    title: str,
    message: str,
    actions: list,
    *,
    element_id: str = "desktop-update-banner",
    status: str | None = None,
    version: str | None = None,
):
    """Render a neutral GOV.UK notification region for optional service actions."""
    action_content = list(actions) if isinstance(actions, (list, tuple)) else [actions]
    return html.Div(
        [
            html.H2(title, className="govuk-notification-banner__title", id=f"{element_id}-title"),
            html.Div(
                [html.P(message, className="govuk-body"), *action_content],
                className="govuk-notification-banner__content",
            ),
        ],
        id=element_id,
        className="govuk-notification-banner",
        role="region",
        **{
            "aria-labelledby": f"{element_id}-title",
            "data-module": "govuk-notification-banner",
            "data-update-status": status,
            "data-update-version": version,
        },
    )


def build_feedback_message(
    title: str,
    message: str,
    *,
    element_id: str | None = None,
    inset: bool = False,
):
    """Render a heading and explanatory text using shared GOV.UK typography."""
    content = [
        html.H2(title, className="govuk-heading-m"),
        html.P(message, className="govuk-body"),
    ]
    props = {"id": element_id} if element_id else {}
    if inset:
        return html.Div(content, className="govuk-inset-text", role="status", **props)
    return html.Div(content, role="status", **props)


def build_template_download_link(filename: str, href: str):
    return html.A(
        f"Download {filename}",
        href=href,
        download=filename,
        className="govuk-link",
    )


def build_download_button(label: str, href: str, *, filename: str, secondary: bool = False):
    """Render a GOV.UK button-style link for an immediate file download."""
    return html.A(
        label,
        href=href,
        download=filename,
        className="govuk-button govuk-button--secondary" if secondary else "govuk-button",
        role="button",
        **{"data-module": "govuk-button"},
    )


def build_primary_button(label: str, *, element_id: str | None = None, type: str = "button"):
    props = {"id": element_id} if element_id else {}
    return html.Button(
        label,
        type=type,
        className="govuk-button",
        **{"data-module": "govuk-button"},
        **props,
    )


def build_secondary_button(label: str, *, element_id: str | None = None, type: str = "button"):
    """Render the GOV.UK Design System secondary button variant."""
    props = {"id": element_id} if element_id else {}
    return html.Button(
        label,
        type=type,
        className="govuk-button govuk-button--secondary",
        **{"data-module": "govuk-button"},
        **props,
    )


def build_warning_button(label: str, *, element_id: str | None = None, type: str = "button"):
    """Render a red GOV.UK warning button for destructive actions."""
    props = {"id": element_id} if element_id else {}
    return html.Button(
        label,
        type=type,
        className="govuk-button govuk-button--warning",
        **{"data-module": "govuk-button"},
        **props,
    )


def build_link_button(
    label: str,
    href: str,
    *,
    variant: str = "secondary",
    element_id: str | None = None,
):
    """Render an internal navigation link with the GOV.UK button treatment."""
    variants = {
        "primary": "govuk-button",
        "secondary": "govuk-button govuk-button--secondary",
        "warning": "govuk-button govuk-button--warning",
    }
    if variant not in variants:
        raise ValueError("variant must be primary, secondary or warning")
    props = {"id": element_id} if element_id else {}
    return dcc.Link(label, href=href, className=variants[variant], **props)


def build_back_link(
    label: str = "Back",
    href: str = "#",
    *,
    element_id: str | None = None,
    preserve_scroll: bool = False,
):
    """Render an in-app back link without reloading session-scoped page state."""
    props = {"id": element_id} if element_id else {}
    class_name = "govuk-back-link app-preserve-scroll-link" if preserve_scroll else "govuk-back-link"
    return dcc.Link(label, href=href, className=class_name, **props)


def build_status_tag(label: str, *, status: str):
    allowed_statuses = {"open", "closed", "success", "failure", "pending"}
    if status not in allowed_statuses:
        raise ValueError(f"status must be one of: {', '.join(sorted(allowed_statuses))}")
    colour = {
        "open": "green",
        "closed": "grey",
        "success": "green",
        "failure": "red",
        "pending": "yellow",
    }[status]
    return html.Strong(label, className=f"govuk-tag govuk-tag--{colour}")


def build_progress_indicator(
    label: str,
    *,
    value: int | None,
    maximum: int = 100,
    element_id: str = "validation-progress",
):
    current = None if value is None else max(0, min(value, maximum))
    progress_attributes = {
        "id": f"{element_id}-progress",
        "max": maximum,
        "aria-labelledby": f"{element_id}-label",
    }
    if current is not None:
        progress_attributes["value"] = str(current)
    return html.Div(
        [
            html.Div(label, className="govuk-body", id=f"{element_id}-label"),
            html.Progress(**progress_attributes),
        ],
        className="govuk-form-group",
    )


def validation_progress_message(stage: str) -> str:
    """Map a validation stage to its shared user-facing progress message."""
    if stage == "running_checks":
        return "Running your checks"
    return "Checking your workbooks"


def validation_progress_detail(stage: str) -> str:
    """Give a short explanation of the current validation stage."""
    if stage == "running_checks":
        return (
            "We’re comparing worksheet structure and formulas, then checking for "
            "Excel errors and unexpected formulas. Large workbooks can take several minutes."
        )
    return (
        "We’re checking that both files are valid workbooks and can be compared. "
        "This can take several minutes for large files. The checks will start when this is done."
    )


def _duration_text(seconds: int) -> str:
    seconds = max(0, int(seconds))
    hours, remaining_seconds = divmod(seconds, 3_600)
    minutes, remaining_seconds = divmod(remaining_seconds, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    if remaining_seconds or (not hours and not minutes):
        parts.append(
            f"{remaining_seconds} second" + ("s" if remaining_seconds != 1 else "")
        )
    return " ".join(parts)


def validation_progress_timing(elapsed_seconds: int, estimated_seconds: int | None) -> str:
    """Format a display-only elapsed timer and a clearly approximate estimate."""
    elapsed = max(0, int(elapsed_seconds))
    text = f"Time elapsed: {_duration_text(elapsed)}."
    if estimated_seconds is not None:
        estimate = max(1, int(estimated_seconds))
        text += f" Estimated time: about {_duration_text(estimate)}."
        if elapsed > estimate:
            text += " Larger or complex workbooks can take longer."
    return text


def build_validation_progress_content(
    stage: str,
    *,
    elapsed_seconds: int = 0,
    estimated_seconds: int | None = None,
    element_id: str = "validation-progress",
):
    """Compose the same GOV.UK progress copy for basic and managed checks."""
    return [
        html.H1(
            validation_progress_message(stage),
            id=f"{element_id}-stage",
            className="govuk-heading-xl",
            role="status",
            **{"aria-live": "polite"},
        ),
        html.P(validation_progress_detail(stage), className="govuk-body"),
        html.P(
            validation_progress_timing(elapsed_seconds, estimated_seconds),
            id=f"{element_id}-elapsed",
            className="govuk-hint",
            **{"aria-live": "off"},
        ),
    ]


def build_progress_region(
    label: str,
    *,
    value: int | None,
    element_id: str,
    maximum: int = 100,
    interval_ms: int = 300,
    interval_enabled: bool = False,
    hidden: bool = False,
    cancel_button_id: str | None = None,
):
    """Build a shared progress region with its animation/polling interval."""
    if interval_ms < 1:
        raise ValueError("interval_ms must be a positive integer")
    children = [
        build_progress_indicator(
            label,
            value=value,
            maximum=maximum,
            element_id=element_id,
        ),
        dcc.Interval(
            id=f"{element_id}-tick",
            interval=interval_ms,
            n_intervals=0,
            disabled=not interval_enabled,
        ),
    ]
    if cancel_button_id:
        children.append(
            build_action_group(
                [build_progress_cancel_action(cancel_button_id)],
                element_id=f"{element_id}-cancel-action",
            )
        )
    return html.Div(
        children,
        id=f"{element_id}-region",
        hidden=hidden,
        **{"aria-live": "polite"},
    )


def build_progress_cancel_action(
    button_id: str,
):
    """Build the optional shared cancel button used while a job is running."""
    return build_secondary_button("Cancel validation", element_id=button_id)


def build_data_table(
    headers: list[str],
    rows: list[list[object]],
    *,
    caption: str,
    first_column_is_row_header: bool = False,
):
    if any(len(row) != len(headers) for row in rows):
        raise ValueError("Each data table row must have the same number of cells as headers")
    table = html.Table(
        [
            html.Caption(caption, className="govuk-visually-hidden"),
            html.Thead(
                html.Tr(
                    [
                        html.Th(header, scope="col", className="govuk-table__header")
                        for header in headers
                    ],
                    className="govuk-table__row",
                ),
                className="govuk-table__head",
            ),
            html.Tbody(
                [
                    html.Tr(
                        [
                            html.Th(value, scope="row", className="govuk-table__header")
                            if first_column_is_row_header and index == 0
                            else html.Td(value, className="govuk-table__cell")
                            for index, value in enumerate(row)
                        ],
                        className="govuk-table__row",
                    )
                    for row in rows
                ],
                className="govuk-table__body",
            ),
        ],
        className="govuk-table",
    )
    return html.Div(
        table,
        className="app-table-scroll",
        role="region",
        tabIndex=0,
        **{"aria-label": caption},
    )


def build_validation_results(
    title: str,
    message: str,
    workbook_filename: str,
    outcome_rows: list[list[object]],
    *,
    download_button_id: str,
    section_id: str,
    heading_id: str,
    status_table=None,
):
    """Render workbook validation outcomes with shared GOV.UK presentation."""
    children = [
        build_notification_banner(
            title,
            message,
            kind="success" if title == "Validation complete" else "failure",
        ),
        html.H2(
            f"Results for {workbook_filename}",
            id=heading_id,
            className="govuk-heading-l",
        ),
        html.H2("Check status", className="govuk-heading-m"),
        status_table
        if status_table is not None
        else build_data_table(
            ["Check", "Status", "Issues"],
            outcome_rows,
            caption="Validation check results",
            first_column_is_row_header=True,
        ),
        build_action_group(
            [build_primary_button("Download results (.ods)", element_id=download_button_id)]
        ),
    ]
    return html.Section(
        children,
        id=section_id,
        **{"aria-labelledby": heading_id},
    )


def build_validation_check_status_table(
    outcomes: Sequence[Mapping],
    events: Sequence[Mapping],
    *,
    link_for_rule: Callable[[str, str], object] | None = None,
    caption: str = "Validation check results",
):
    """Render one shared status row per check, linking checks that have details."""
    rules_with_details = {event.get("rule_code") for event in events}
    status_labels = {
        "passed": "Passed",
        "issues": "Issues found",
        "warning": "Passed with warnings",
        "not_run": "Not run",
    }
    rows = []
    for outcome in outcomes:
        rule_code = outcome["rule_code"]
        label = outcome["label"]
        check = (
            link_for_rule(rule_code, label)
            if link_for_rule is not None and rule_code in rules_with_details
            else label
        )
        rows.append(
            [
                check,
                status_labels.get(outcome.get("status"), "Not run"),
                str(outcome.get("issue_count", 0)),
            ]
        )
    return build_data_table(
        ["Check", "Status", "Issues"],
        rows,
        caption=caption,
        first_column_is_row_header=True,
    )


def build_destructive_link(label: str, href: str):
    """Render a red, underlined link for a destructive company action."""
    return html.A(label, href=href, className="govuk-link app-link--destructive")


def build_warning_text(text: str):
    """Render accessible GOV.UK warning text for an important consequence."""
    return html.Div(
        [
            html.Span("!", className="govuk-warning-text__icon", **{"aria-hidden": "true"}),
            html.Strong(
                [html.Span("Warning", className="govuk-visually-hidden"), text],
                className="govuk-warning-text__text",
            ),
        ],
        className="govuk-warning-text",
    )


def build_service_footer(
    *,
    help_href: str,
    report_href: str,
    version: str,
):
    """Add service help and reporting links to the shared GOV.UK footer."""
    return build_footer(
        service_links=[
            ("Help using this service", help_href),
            ("Report a problem with this page", report_href),
            FooterLink(
                "Source code on GitHub",
                SOURCE_CODE_URL,
            ),
        ],
        version=version,
    )

