from base64 import b64decode
from io import BytesIO
import json

import dash
from dash import ALL, Input, MATCH, Output, State, dash_table, dcc, html
from dash.exceptions import PreventUpdate

from components.service_upload import build_service_upload_block
from refactor.services.data_validation_api import InvalidWorkbookError, validate_workbooks
from online_auth import (
    check_token_access,
    download_sharepoint_item,
    get_cached_access_status,
    list_fabric_lakehouses,
    list_fabric_workspaces,
    list_lakehouse_files,
    transfer_sharepoint_file_to_lakehouse,
    list_sharepoint_drive_items,
    list_sharepoint_resources,
)


SERVICE_DETAIL_PAGES = [
    {
        "label": "Data Validation Service",
        "path": "/services/data-validation",
        "summary": "Check a final workbook against its template.",
        "description": "Upload two XLSX files to check the final workbook.",
        "highlights": [
            "Compares worksheets, dimensions, and formulas.",
            "Checks for formula errors and primary key issues.",
        ],
        "modes": [
            {
                "slug": "offline",
                "label": "File uploads",
                "summary": "Run workbook checks locally.",
                "description": "Choose a template workbook and a final workbook.",
                "steps": [],
            },
        ],
    }
]


def _mode_card(service: dict, mode: dict):
    return html.Div(
        className="govuk-grid-column-one-half-from-desktop govuk-!-margin-bottom-4",
        children=[
            html.H3(mode["label"], className="govuk-heading-m"),
            html.P(mode["summary"], className="govuk-body"),
            html.P(mode["description"], className="govuk-body"),
            html.Ul(
                className="govuk-list govuk-list--bullet",
                children=[html.Li(step, className="govuk-body") for step in mode.get("steps", [])],
            ),
            dcc.Link(
                "Upload workbooks",
                href=f"{service['path']}/{mode['slug']}",
                className="govuk-button govuk-button--secondary govuk-!-margin-top-3",
            ),
        ],
    )


def build_service_detail_content(service: dict):
    return html.Div(
        className="govuk-grid-row govuk-!-margin-bottom-6",
        children=[
            html.Div(
                className="govuk-grid-column-full",
                children=[
                    html.H2(service["label"], className="govuk-heading-l"),
                    html.P(service["summary"], className="govuk-body"),
                    html.P(service["description"], className="govuk-body"),
                    html.Ul(
                        className="govuk-list govuk-list--bullet govuk-!-margin-bottom-0",
                        children=[
                            html.Li(highlight, className="govuk-body")
                            for highlight in service.get("highlights", [])
                        ],
                    ),
                    html.Div(
                        className="govuk-grid-row govuk-!-margin-top-6",
                        children=[_mode_card(service, mode) for mode in service.get("modes", [])],
                    ),
                ],
            )
        ],
    )


def build_offline_mode_app(service: dict):
    template_upload = {"type": "service-detail-upload", "index": service["path"], "role": "template"}
    final_upload = {"type": "service-detail-upload", "index": service["path"], "role": "final"}
    template_filename = {"type": "service-upload-filename", "index": service["path"], "role": "template"}
    final_filename = {"type": "service-upload-filename", "index": service["path"], "role": "final"}
    table_output = {"type": "union-table", "index": service["path"]}

    return html.Div(
        className="app-grid-row govuk-!-margin-bottom-6",
        children=[
            html.Div(
                className="govuk-grid-column-full",
                children=[
                    html.Div(
                        className="govuk-grid-row",
                        children=[
                            html.Div(
                                className="govuk-grid-column-one-half",
                                children=[
                                    build_service_upload_block("Upload template", template_upload, template_filename),
                                ],
                            ),
                            html.Div(
                                className="govuk-grid-column-one-half",
                                children=[
                                    build_service_upload_block("Upload final workbook", final_upload, final_filename),
                                ],
                            ),
                        ],
                    ),
                    dcc.Loading(
                        id={"type": "service-upload-loading", "index": service["path"]},
                        children=html.Div(id=table_output, className="govuk-!-margin-top-4"),
                        delay_show=250,
                        custom_spinner=html.P(
                            "Checking workbooks…",
                            className="govuk-body govuk-!-margin-bottom-0",
                            role="status",
                        ),
                        parent_style={"minHeight": "2rem"},
                    ),
                ],
            )
        ],
    )


def register_workbook_validation_callbacks(app):
    @app.callback(
        Output({"type": "service-upload-filename", "index": MATCH, "role": MATCH}, "children"),
        Input({"type": "service-detail-upload", "index": MATCH, "role": MATCH}, "filename"),
    )
    def show_upload_filename(filename):
        return filename or "No file chosen"

    @app.callback(
        Output({"type": "union-table", "index": MATCH}, "children"),
        Input({"type": "service-detail-upload", "index": MATCH, "role": "template"}, "contents"),
        Input({"type": "service-detail-upload", "index": MATCH, "role": "final"}, "contents"),
    )
    def validate_uploaded_workbooks(template_contents, final_contents):
        if not template_contents or not final_contents:
            return None

        try:
            with (
                _decode_workbook_upload(template_contents, "template") as template,
                _decode_workbook_upload(final_contents, "final") as final,
            ):
                issues = validate_workbooks(template, final)
        except InvalidWorkbookError as exc:
            return html.P(str(exc), className="govuk-error-message", role="alert")

        if issues.empty:
            return html.P("No issues found", className="govuk-body", role="status")

        return dash_table.DataTable(
            data=issues.astype(object).where(issues.notna(), None).to_dict("records"),
            columns=[{"name": column, "id": column} for column in issues.columns],
            sort_action="native",
            filter_action="native",
            page_action="none",
            style_table={"overflowX": "auto"},
            style_cell={"textAlign": "left", "minWidth": "120px", "whiteSpace": "normal"},
            style_header={"fontWeight": "bold"},
        )


def _decode_workbook_upload(contents: str, label: str) -> BytesIO:
    try:
        _, separator, encoded = contents.partition(",")
        if not separator or not encoded:
            raise ValueError("Missing upload data")
        return BytesIO(b64decode(encoded, validate=True))
    except ValueError as exc:
        raise InvalidWorkbookError(
            f"The {label} workbook could not be read. Choose a valid XLSX file."
        ) from exc


def _build_online_mode_panel_children(service: dict, mode: dict, force_auth: bool = False):
    detail_children = []
    sharepoint_drives = None
    sharepoint_status = "Tokens must be refreshed before browsing."
    if force_auth:
        success, payload = check_token_access(force=True)
        detail_message = (
            "Authentication succeeded."
            if success
            else f"Authentication failed: {payload}"
        )
        detail_children.append(
            html.P(detail_message, className="govuk-body govuk-!-margin-bottom-0")
        )
        if success:
            detail_children.append(
                html.P(
                    "Tokens cached for Fabric and SharePoint requests.",
                    className="govuk-body govuk-!-margin-bottom-0",
                )
            )
            drives_success, drives_payload = list_sharepoint_resources()
            if drives_success:
                sharepoint_drives = drives_payload
                sharepoint_status = "Select a drive to begin browsing."
            else:
                sharepoint_status = f"SharePoint drives unavailable: {drives_payload}"

    is_authenticated, status_message = get_cached_access_status()
    button_text = "Authenticate SharePoint" if not is_authenticated else "Refresh SharePoint"
    button_id = {"type": "online-auth-button", "service": service["path"], "mode": mode["slug"]}

    children = [
        html.Div(
            className="govuk-grid-row govuk-!-margin-bottom-3",
            children=[
                html.Div(
                    className="govuk-grid-column-one-half",
                    children=[
                        html.Button(
                            button_text,
                            id=button_id,
                            n_clicks=0,
                            className="govuk-button govuk-button--secondary",
                            type="button",
                        )
                    ],
                ),
                html.Div(
                    status_message,
                    className="govuk-body govuk-!-margin-top-0",
                ),
            ],
        ),
        *(
            [
                html.Div(
                    className="govuk-!-margin-top-2",
                    children=detail_children,
                )
            ]
            if detail_children
            else []
        ),
    ]
    children.append(build_sharepoint_explorer(service, mode, sharepoint_drives, sharepoint_status))
    children.append(build_fabric_explorer(service, mode))
    return children


def build_online_mode_panel(service: dict, mode: dict):
    return html.Div(
        id={"type": "online-mode-panel", "service": service["path"], "mode": mode["slug"]},
        className="govuk-!-margin-top-4",
        children=_build_online_mode_panel_children(service, mode),
    )


def build_mode_detail(service: dict, mode: dict):
    sections = [
        html.H2(
            f"{service['label']} - {mode['label']}",
            className="govuk-heading-l",
        ),
        html.P(mode["description"], className="govuk-body"),
        html.Ul(
            className="govuk-list govuk-list--bullet govuk-!-margin-bottom-0",
            children=[html.Li(step, className="govuk-body") for step in mode.get("steps", [])],
        ),
        dcc.Link(
            "Back to service overview",
            href=service["path"],
            className="govuk-link govuk-!-margin-top-3 govuk-!-display-inline-block",
        ),
    ]
    if mode["slug"] == "offline":
        sections.append(html.Hr(className="govuk-section-break govuk-section-break--visible"))
        sections.append(build_offline_mode_app(service))
    elif mode["slug"] == "online":
        sections.append(html.Hr(className="govuk-section-break govuk-section-break--visible"))
        sections.append(build_online_mode_panel(service, mode))

    return html.Div(
        className="govuk-grid-row govuk-!-margin-bottom-6",
        children=[html.Div(className="govuk-grid-column-full", children=sections)],
    )


def _explorer_id(service_path: str, mode_slug: str, kind: str, **extra):
    base = {"type": f"sharepoint-{kind}", "service": service_path, "mode": mode_slug}
    base.update(extra)
    return base


def _find_item_name(items: list[dict], item_id: str) -> str | None:
    for item in items:
        if item.get("id") == item_id:
            return item.get("name")
    return None


def _render_sharepoint_item(item: dict, service_path: str, mode_slug: str):
    label = item.get("name", "Untitled")
    is_folder = item.get("isFolder")
    return html.Li(
        className="govuk-!-margin-bottom-1",
        children=[
            html.Div(label, className="govuk-body"),
            html.Div(
                (
                    html.Button(
                        "Open folder",
                        id=_explorer_id(service_path, mode_slug, "folder-open", item=item.get("id")),
                        n_clicks=0,
                        className="govuk-button govuk-button--secondary govuk-!-margin-top-1",
                        type="button",
                    )
                    if is_folder
                    else html.Div(
                        children=[
                            html.Button(
                                "Select file",
                                id=_explorer_id(
                                    service_path,
                                    mode_slug,
                                    "file-select",
                                    item=item.get("id"),
                                ),
                                n_clicks=0,
                                className="govuk-button govuk-button--secondary govuk-!-margin-top-1",
                                type="button",
                            ),
                            html.Button(
                                "Download file",
                                id=_explorer_id(
                                    service_path,
                                    mode_slug,
                                    "file-download",
                                    item=item.get("id"),
                                ),
                                n_clicks=0,
                                className="govuk-button govuk-button--secondary govuk-!-margin-top-1 govuk-!-margin-left-2",
                                type="button",
                            ),
                        ],
                        className="govuk-button-group",
                    )
                ),
                className="govuk-!-margin-top-1",
            ),
        ],
    )


def _render_sharepoint_items_list(
    items: list[dict],
    state: dict,
    service_path: str,
    mode_slug: str,
):
    children = []
    drive_id = state.get("drive_id")
    if not drive_id:
        children.append(html.P("Select a drive to begin browsing.", className="govuk-body"))
        return children
    if not items:
        children.append(html.P("This folder is empty.", className="govuk-body"))
    else:
        children.append(
            html.Ul(
                className="govuk-list govuk-list--bullet",
                children=[
                    _render_sharepoint_item(item, service_path, mode_slug)
                    for item in items
                ],
            )
        )
    return children


def _format_breadcrumbs(state: dict):
    drive_name = state.get("drive_name") or "Selected drive"
    breadcrumbs = [drive_name] + [crumb.get("name", "Folder") for crumb in state.get("breadcrumbs", [])]
    return " / ".join(breadcrumbs)


def build_sharepoint_explorer(
    service: dict,
    mode: dict,
    drives: list[dict] | None = None,
    status_message: str | None = None,
):
    service_path = service["path"]
    mode_slug = mode["slug"]
    status_id = _explorer_id(service_path, mode_slug, "status")
    dropdown_id = _explorer_id(service_path, mode_slug, "drive-dropdown")
    drives_store_id = _explorer_id(service_path, mode_slug, "drive-store")
    state_store_id = _explorer_id(service_path, mode_slug, "state-store")
    items_store_id = _explorer_id(service_path, mode_slug, "items-store")
    selection_store_id = _explorer_id(service_path, mode_slug, "selection-store")
    selection_id = _explorer_id(service_path, mode_slug, "selection-label")
    items_container_id = _explorer_id(service_path, mode_slug, "items-container")
    breadcrumb_id = _explorer_id(service_path, mode_slug, "breadcrumb")
    download_id = _explorer_id(service_path, mode_slug, "download")

    drive_options = []
    drive_value = None
    if drives:
        drive_options = [
            {"label": drive.get("name", "Drive"), "value": drive.get("id")}
            for drive in drives
        ]
        if drive_options:
            drive_value = drive_options[0]["value"]

    return html.Div(
        className="govuk-!-margin-top-5",
        children=[
            html.H3("SharePoint explorer", className="govuk-heading-s"),
            html.Div(
                className="govuk-body govuk-!-margin-bottom-3",
                id=status_id,
                children=status_message or "Tokens must be refreshed before browsing.",
            ),
            html.Button(
                "Up one level",
                id=_explorer_id(service_path, mode_slug, "folder-back"),
                n_clicks=0,
                className="govuk-button govuk-button--secondary govuk-!-margin-bottom-3",
                type="button",
                disabled=True,
            ),
            dcc.Store(
                id=state_store_id,
                data={"drive_id": None, "drive_name": "", "breadcrumbs": []},
            ),
            dcc.Store(id=selection_store_id, data={}),
            dcc.Store(id=drives_store_id, data={"drives": drives or []}),
            dcc.Store(id=items_store_id, data={"items": []}),
            html.Div(
                id=selection_id,
                className="govuk-body govuk-!-margin-bottom-3",
                children="Selected file: none",
            ),
            html.Div(
                className="govuk-grid-row govuk-!-margin-bottom-4",
                children=[
                    html.Div(
                        className="govuk-grid-column-one-half",
                        children=[
                            html.Label("Select a drive", className="govuk-label"),
                            dcc.Dropdown(
                                id=dropdown_id,
                                options=drive_options,
                                clearable=False,
                                placeholder="Choose a drive",
                                value=drive_value,
                            ),
                        ],
                    ),
                    html.Div(
                        className="govuk-grid-column-one-half",
                        children=[
                            html.Label("Current path", className="govuk-label"),
                            html.Div(id=breadcrumb_id, className="govuk-body govuk-!-margin-top-1"),
                        ],
                    ),
                ],
            ),
            html.Div(
                id=items_container_id,
                className="govuk-panel govuk-panel--confirmation",
                children=html.P("Select a drive to begin browsing.", className="govuk-body"),
            ),
            dcc.Download(id=download_id),
        ],
    )


def _fabric_id(service_path: str, mode_slug: str, kind: str):
    return {"type": f"fabric-{kind}", "service": service_path, "mode": mode_slug}


def build_fabric_explorer(service: dict, mode: dict):
    service_path = service["path"]
    mode_slug = mode["slug"]
    status_workspaces_id = _fabric_id(service_path, mode_slug, "status-workspaces")
    status_lakehouses_id = _fabric_id(service_path, mode_slug, "status-lakehouses")
    status_tables_id = _fabric_id(service_path, mode_slug, "status-tables")
    load_button_id = _fabric_id(service_path, mode_slug, "load-workspaces")
    workspace_store_id = _fabric_id(service_path, mode_slug, "workspace-store")
    lakehouse_store_id = _fabric_id(service_path, mode_slug, "lakehouse-store")
    file_store_id = _fabric_id(service_path, mode_slug, "file-store")
    workspace_dropdown_id = _fabric_id(service_path, mode_slug, "workspace-dropdown")
    lakehouse_dropdown_id = _fabric_id(service_path, mode_slug, "lakehouse-dropdown")
    file_list_id = _fabric_id(service_path, mode_slug, "file-list")
    transfer_button_id = _fabric_id(service_path, mode_slug, "transfer")
    transfer_status_id = _fabric_id(service_path, mode_slug, "transfer-status")
    fabric_selection_id = _fabric_id(service_path, mode_slug, "selection-label")
    sharepoint_selection_store = _explorer_id(service_path, mode_slug, "selection-store")

    return html.Div(
        className="govuk-!-margin-top-6",
        children=[
            html.H3("Fabric explorer", className="govuk-heading-s"),
            html.P(
                "Authenticate Fabric to browse workspaces and lakehouses.",
                className="govuk-body",
            ),
            html.Div(id=status_workspaces_id, className="govuk-body govuk-!-margin-bottom-1"),
            html.Div(id=status_lakehouses_id, className="govuk-body govuk-!-margin-bottom-1"),
            html.Div(id=status_tables_id, className="govuk-body govuk-!-margin-bottom-3"),
            html.Button(
                "Authenticate Fabric",
                id=load_button_id,
                n_clicks=0,
                className="govuk-button govuk-button--secondary govuk-!-margin-bottom-3",
                type="button",
            ),
            dcc.Store(id=workspace_store_id, data={"workspaces": []}),
            dcc.Store(id=lakehouse_store_id, data={"lakehouses": []}),
            dcc.Store(id=file_store_id, data={"files": []}),
            html.Div(
                className="govuk-grid-row govuk-!-margin-bottom-4",
                children=[
                    html.Div(
                        className="govuk-grid-column-one-half",
                        children=[
                            html.Label("Workspace", className="govuk-label"),
                            dcc.Dropdown(
                                id=workspace_dropdown_id,
                                options=[],
                                placeholder="Select a workspace",
                                clearable=False,
                            ),
                        ],
                    ),
                    html.Div(
                        className="govuk-grid-column-one-half",
                        children=[
                            html.Label("Lakehouse", className="govuk-label"),
                            dcc.Dropdown(
                                id=lakehouse_dropdown_id,
                                options=[],
                                placeholder="Select a lakehouse",
                                clearable=False,
                            ),
                        ],
                    ),
                ],
            ),
            html.Div(id=file_list_id, className="govuk-body"),
            html.H4("Transfer to lakehouse", className="govuk-heading-s"),
            html.Div(id=fabric_selection_id, className="govuk-body govuk-!-margin-bottom-2"),
            html.Button(
                "Copy selected file to Uploads",
                id=transfer_button_id,
                n_clicks=0,
                className="govuk-button govuk-button--secondary govuk-!-margin-bottom-2",
                type="button",
            ),
            html.Div(id=transfer_status_id, className="govuk-body govuk-!-margin-bottom-3"),
            html.P(
                "Lakehouse files are listed from OneLake (Files).",
                className="govuk-hint",
            ),
        ],
    )


def find_service_by_path(path: str):
    for service in SERVICE_DETAIL_PAGES:
        if service["path"] == path:
            return service
    return None


def find_mode_by_slug(service: dict | None, slug: str):
    if not service:
        return None
    for mode in service.get("modes", []):
        if mode["slug"] == slug:
            return mode
    return None


def register_online_mode_callbacks(app):
    @app.callback(
        Output({"type": "online-mode-panel", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "online-auth-button", "service": MATCH, "mode": MATCH}, "n_clicks"),
        prevent_initial_call=True,
    )
    def refresh_online_mode_panel(n_clicks):
        if not dash.callback_context.triggered:
            raise PreventUpdate
        triggered = dash.callback_context.triggered[0]
        component_id = json.loads(triggered["prop_id"].split(".")[0])
        service_path = component_id.get("service")
        mode_slug = component_id.get("mode")
        service = find_service_by_path(service_path)
        mode = find_mode_by_slug(service, mode_slug)
        if not service or not mode:
            raise PreventUpdate
        return _build_online_mode_panel_children(service, mode, force_auth=True)

    _register_sharepoint_callbacks(app)
    _register_fabric_callbacks(app)


def _register_sharepoint_callbacks(app):
    @app.callback(
        Output({"type": "sharepoint-items-container", "service": MATCH, "mode": MATCH}, "children"),
        Output({"type": "sharepoint-items-store", "service": MATCH, "mode": MATCH}, "data"),
        Output({"type": "sharepoint-state-store", "service": MATCH, "mode": MATCH}, "data"),
        Output({"type": "sharepoint-status", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "sharepoint-drive-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        Input(
            {"type": "sharepoint-folder-open", "service": MATCH, "mode": MATCH, "item": ALL},
            "n_clicks",
        ),
        Input(
            {"type": "sharepoint-folder-back", "service": MATCH, "mode": MATCH},
            "n_clicks",
        ),
        State({"type": "sharepoint-state-store", "service": MATCH, "mode": MATCH}, "data"),
        State({"type": "sharepoint-items-store", "service": MATCH, "mode": MATCH}, "data"),
        State({"type": "sharepoint-drive-store", "service": MATCH, "mode": MATCH}, "data"),
        prevent_initial_call=True,
    )
    def update_sharepoint_items(
        drive_value,
        folder_open_clicks,
        folder_back_clicks,
        state_data,
        items_cache,
        drives_data,
    ):
        if not dash.callback_context.triggered:
            raise PreventUpdate
        trigger = dash.callback_context.triggered[0]
        component_id = json.loads(trigger["prop_id"].split(".")[0])
        action_type = component_id.get("type")
        service_path = component_id.get("service")
        mode_slug = component_id.get("mode")

        state = state_data or {"drive_id": None, "drive_name": "", "breadcrumbs": []}
        items_cache = items_cache or {"items": []}
        drives = (drives_data or {}).get("drives", [])

        if action_type == "sharepoint-drive-dropdown":
            drive_id = drive_value
            drive_name = next((drive.get("name") for drive in drives if drive.get("id") == drive_id), "")
            state = {"drive_id": drive_id, "drive_name": drive_name, "breadcrumbs": []}
            folder_id = None
        elif action_type == "sharepoint-folder-open":
            # Pattern-matching inputs can trigger when the list of buttons is created.
            # Ignore those "all zeros" cases; only react to an actual click.
            if not folder_open_clicks or max((count or 0) for count in folder_open_clicks) == 0:
                raise PreventUpdate
            drive_id = component_id.get("drive") or state.get("drive_id")
            folder_id = component_id.get("item")
            if not folder_id:
                raise PreventUpdate
            folder_name = _find_item_name(items_cache.get("items", []), folder_id) or "Folder"
            breadcrumbs = state.get("breadcrumbs", [])[:]
            breadcrumbs.append({"id": folder_id, "name": folder_name})
            state = {
                "drive_id": drive_id,
                "drive_name": state.get("drive_name", ""),
                "breadcrumbs": breadcrumbs,
            }
        elif action_type == "sharepoint-folder-back":
            if not folder_back_clicks:
                raise PreventUpdate
            drive_id = state.get("drive_id")
            breadcrumbs = state.get("breadcrumbs", [])[:]
            if breadcrumbs:
                breadcrumbs.pop()
            folder_id = breadcrumbs[-1]["id"] if breadcrumbs else None
            state = {
                "drive_id": drive_id,
                "drive_name": state.get("drive_name", ""),
                "breadcrumbs": breadcrumbs,
            }
        else:
            raise PreventUpdate

        if not drive_id:
            children = [html.P("Select a drive to begin browsing.", className="govuk-body")]
            return children, items_cache, state, "Select a drive to continue."

        success, payload = list_sharepoint_drive_items(drive_id, folder_id)
        if not success:
            message = f"Unable to list SharePoint contents: {payload}"
            return [html.P(message, className="govuk-body")], items_cache, state, message

        items = payload
        children = _render_sharepoint_items_list(items, state, service_path, mode_slug)
        message = f"Showing {len(items)} items | {_format_breadcrumbs(state)}"
        return children, {"items": items}, state, message

    @app.callback(
        Output({"type": "sharepoint-breadcrumb", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "sharepoint-state-store", "service": MATCH, "mode": MATCH}, "data"),
    )
    def render_sharepoint_breadcrumbs(state_data):
        if not state_data or not state_data.get("drive_id"):
            return html.P("Not browsing yet.", className="govuk-body")
        return html.P(_format_breadcrumbs(state_data), className="govuk-body govuk-!-margin-top-1")

    @app.callback(
        Output({"type": "sharepoint-folder-back", "service": MATCH, "mode": MATCH}, "disabled"),
        Input({"type": "sharepoint-state-store", "service": MATCH, "mode": MATCH}, "data"),
    )
    def set_back_disabled(state_data):
        breadcrumbs = (state_data or {}).get("breadcrumbs", [])
        return not bool(breadcrumbs)

    @app.callback(
        Output({"type": "sharepoint-download", "service": MATCH, "mode": MATCH}, "data"),
        Input(
            {"type": "sharepoint-file-download", "service": MATCH, "mode": MATCH, "item": ALL},
            "n_clicks",
        ),
        State({"type": "sharepoint-items-store", "service": MATCH, "mode": MATCH}, "data"),
        State({"type": "sharepoint-state-store", "service": MATCH, "mode": MATCH}, "data"),
        prevent_initial_call=True,
    )
    def download_sharepoint_file(n_clicks, items_store, state_data):
        if not n_clicks or max((count or 0) for count in n_clicks) == 0:
            # The callback can trigger when the list of buttons is created; don't download anything then.
            raise PreventUpdate
        if not dash.callback_context.triggered:
            raise PreventUpdate
        triggered = dash.callback_context.triggered[0]
        component_id = json.loads(triggered["prop_id"].split(".")[0])
        drive_id = component_id.get("drive")
        item_id = component_id.get("item")
        if not item_id:
            raise PreventUpdate
        items = items_store.get("items", []) if items_store else []
        file_name = next((item.get("name") for item in items if item.get("id") == item_id), "download.xlsx")
        drive_id = drive_id or (state_data or {}).get("drive_id")
        if not drive_id:
            raise PreventUpdate
        success, payload = download_sharepoint_item(drive_id, item_id)
        if not success:
            raise PreventUpdate
        return dcc.send_bytes(lambda buffer: buffer.write(payload), file_name)

    @app.callback(
        Output({"type": "sharepoint-selection-store", "service": MATCH, "mode": MATCH}, "data"),
        Output({"type": "sharepoint-selection-label", "service": MATCH, "mode": MATCH}, "children"),
        Input(
            {"type": "sharepoint-file-select", "service": MATCH, "mode": MATCH, "item": ALL},
            "n_clicks",
        ),
        State({"type": "sharepoint-items-store", "service": MATCH, "mode": MATCH}, "data"),
        State({"type": "sharepoint-state-store", "service": MATCH, "mode": MATCH}, "data"),
        prevent_initial_call=True,
    )
    def select_sharepoint_file(n_clicks, items_store, state_data):
        if not n_clicks or max((count or 0) for count in n_clicks) == 0:
            raise PreventUpdate
        if not dash.callback_context.triggered:
            raise PreventUpdate
        triggered = dash.callback_context.triggered[0]
        component_id = json.loads(triggered["prop_id"].split(".")[0])
        item_id = component_id.get("item")
        if not item_id:
            raise PreventUpdate
        items = items_store.get("items", []) if items_store else []
        selected = next((item for item in items if item.get("id") == item_id), None)
        if not selected:
            raise PreventUpdate
        drive_id = (state_data or {}).get("drive_id")
        if not drive_id:
            raise PreventUpdate
        name = selected.get("name", "selected file")
        return (
            {"drive_id": drive_id, "item_id": item_id, "name": name},
            f"Selected file: {name}",
        )


def _register_fabric_callbacks(app):
    @app.callback(
        Output({"type": "fabric-workspace-store", "service": MATCH, "mode": MATCH}, "data"),
        Output({"type": "fabric-status-workspaces", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "fabric-load-workspaces", "service": MATCH, "mode": MATCH}, "n_clicks"),
        prevent_initial_call=True,
    )
    def load_fabric_workspaces(n_clicks):
        success, payload = list_fabric_workspaces()
        if not success:
            return {"workspaces": []}, f"Workspaces unavailable: {payload}"
        return {"workspaces": payload}, f"Loaded {len(payload)} workspaces."

    @app.callback(
        Output({"type": "fabric-workspace-dropdown", "service": MATCH, "mode": MATCH}, "options"),
        Output({"type": "fabric-workspace-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        Input({"type": "fabric-workspace-store", "service": MATCH, "mode": MATCH}, "data"),
        State({"type": "fabric-workspace-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        prevent_initial_call=True,
    )
    def update_workspace_dropdown(workspace_data, current_value):
        if not workspace_data:
            raise PreventUpdate
        workspaces = workspace_data.get("workspaces", [])
        if not workspaces:
            return [], None
        options = [
            {"label": workspace.get("displayName", "Workspace"), "value": workspace.get("id")}
            for workspace in workspaces
        ]
        values = [option["value"] for option in options]
        next_value = current_value if current_value in values else values[0]
        return options, next_value

    @app.callback(
        Output({"type": "fabric-lakehouse-store", "service": MATCH, "mode": MATCH}, "data"),
        Output({"type": "fabric-lakehouse-dropdown", "service": MATCH, "mode": MATCH}, "options"),
        Output({"type": "fabric-lakehouse-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        Output({"type": "fabric-status-lakehouses", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "fabric-workspace-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        prevent_initial_call=True,
    )
    def load_lakehouses(workspace_id):
        if not workspace_id:
            raise PreventUpdate
        success, payload = list_fabric_lakehouses(workspace_id)
        if not success:
            return {"lakehouses": []}, [], None, f"Lakehouses unavailable: {payload}"
        options = [
            {"label": lakehouse.get("displayName", "Lakehouse"), "value": lakehouse.get("id")}
            for lakehouse in payload
        ]
        next_value = options[0]["value"] if options else None
        return {"lakehouses": payload}, options, next_value, f"Loaded {len(payload)} lakehouses."

    @app.callback(
        Output({"type": "fabric-file-store", "service": MATCH, "mode": MATCH}, "data"),
        Output({"type": "fabric-file-list", "service": MATCH, "mode": MATCH}, "children"),
        Output({"type": "fabric-status-tables", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "fabric-lakehouse-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        State({"type": "fabric-workspace-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        prevent_initial_call=True,
    )
    def load_lakehouse_files(lakehouse_id, workspace_id):
        if not lakehouse_id or not workspace_id:
            raise PreventUpdate
        success, payload = list_lakehouse_files(workspace_id, lakehouse_id)
        if not success:
            message = f"Files unavailable: {payload}"
            return {"files": []}, html.P(message, className="govuk-body"), message
        files = payload
        if not files:
            message = "No files found in this lakehouse."
            return {"files": []}, html.P(message, className="govuk-body"), message
        file_list = html.Ul(
            className="govuk-list govuk-list--bullet",
            children=[
                html.Li(
                    f"{'[DIR]' if entry.get('isDirectory') else '[FILE]'} {entry.get('name', 'Item')}",
                    className="govuk-body",
                )
                for entry in files
            ],
        )
        message = f"Loaded {len(files)} items."
        return {"files": files}, file_list, message

    @app.callback(
        Output({"type": "fabric-selection-label", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "sharepoint-selection-store", "service": MATCH, "mode": MATCH}, "data"),
    )
    def sync_fabric_selection(selection_data):
        if not selection_data:
            return "Selected file: none"
        return f"Selected file: {selection_data.get('name', 'file')}"

    @app.callback(
        Output({"type": "fabric-transfer-status", "service": MATCH, "mode": MATCH}, "children"),
        Input({"type": "fabric-transfer", "service": MATCH, "mode": MATCH}, "n_clicks"),
        State({"type": "fabric-workspace-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        State({"type": "fabric-lakehouse-dropdown", "service": MATCH, "mode": MATCH}, "value"),
        State({"type": "sharepoint-selection-store", "service": MATCH, "mode": MATCH}, "data"),
        prevent_initial_call=True,
    )
    def transfer_sharepoint_to_lakehouse(
        n_clicks, workspace_id, lakehouse_id, selection_data
    ):
        if not n_clicks:
            raise PreventUpdate
        if not selection_data:
            return "Select a SharePoint file first."
        if not workspace_id or not lakehouse_id:
            return "Select a Fabric workspace and lakehouse first."
        success, message = transfer_sharepoint_file_to_lakehouse(
            selection_data.get("drive_id"),
            selection_data.get("item_id"),
            selection_data.get("name", "file"),
            workspace_id,
            lakehouse_id,
        )
        if not success:
            return f"Transfer failed: {message}"
        return message
