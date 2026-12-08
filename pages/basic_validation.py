"""Upload and check-selection page for basic workbook validation."""

from __future__ import annotations

import csv
from io import StringIO
from pathlib import PurePosixPath, PureWindowsPath
import re

from dash import Input, Output, State, dcc, html, no_update
from dash.exceptions import PreventUpdate

from components.validation_service import (
    build_action_group,
    build_checkbox_group,
    build_data_table,
    build_error_summary,
    build_file_upload,
    build_notification_banner,
    build_page_heading,
    build_page_section,
    build_primary_button,
    build_progress_indicator,
)
from services.basic_validation import (
    BasicValidationInputError,
    BasicValidationRequest,
    CHECK_LABELS,
    get_basic_validation_job,
    start_basic_validation,
)


CHECK_OPTIONS = [
    {"label": "Formula difference", "value": "formula_difference"},
    {"label": "Structure difference", "value": "sheet_structure"},
    {"label": "Formula error", "value": "formula_error"},
    {"label": "Unexpected formula", "value": "unexpected_formula"},
]


def _results_csv(result: dict) -> str:
    """Create a complete CSV export of check outcomes and validation findings."""
    output = StringIO(newline="")
    writer = csv.writer(output)
    def write_row(values: list[object]) -> None:
        writer.writerow([_safe_csv_value(value) for value in values])

    write_row(
        [
            "Record type",
            "Check",
            "Status",
            "Issues",
            "Cells checked",
            "Sheet",
            "Cell",
            "Details",
            "Actual value",
            "Expected value",
        ]
    )
    status_labels = {
        "passed": "Passed",
        "issues": "Issues found",
        "warning": "Passed with warnings",
        "not_run": "Not run",
    }
    for outcome in result["outcomes"]:
        write_row(
            [
                "Check",
                outcome["label"],
                status_labels[outcome["status"]],
                outcome["issue_count"],
                outcome["processed_count"],
            ]
        )
    for event in result["events"]:
        event_status = {
            "error": "Issue found",
            "warning": "Warning",
            "not_run": "Not run",
        }[event["type"]]
        write_row(
            [
                "Finding",
                CHECK_LABELS.get(event["rule_code"], event["rule_code"]),
                event_status,
                "",
                "",
                event["sheet_name"] or "",
                event["cell_reference"] or "",
                event["description"],
                event["actual_value"] or "",
                event["expected_value"] or "",
            ]
        )
    return output.getvalue()


def _safe_csv_value(value: object) -> object:
    """Prevent workbook-provided text from being interpreted as a spreadsheet formula."""
    if isinstance(value, str) and value.lstrip(" \t\r\n")[:1] in {"=", "+", "-", "@"}:
        return f"'{value}"
    return value


def _results_filename(candidate_filename: str) -> str:
    basename = PureWindowsPath(candidate_filename).name
    basename = PurePosixPath(basename).name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", PureWindowsPath(basename).stem).strip(".-")
    return f"{stem or 'workbook'}-validation-results.csv"


def build_basic_validation_content():
    selected_checks = [option["value"] for option in CHECK_OPTIONS]
    return html.Div(
        html.Div(
            [
                build_page_heading(
                    "Basic validation",
                    intro="Upload your workbooks and choose checks",
                    hint=(
                        "Upload a final Excel workbook and its template. Choose which of the four "
                        "checks to include; all checks are selected by default. The two files "
                        "must be 100 MB or smaller in total."
                    ),
                ),
                build_page_section(
                    "Upload files",
                    [
                        build_file_upload(
                            "Final Excel workbook",
                            "basic-validation-final",
                            accept=".xlsx",
                            hint="Choose the completed workbook you want to check.",
                        ),
                        html.P(id="basic-validation-final-status", className="govuk-body"),
                        build_file_upload(
                            "Excel template",
                            "basic-validation-template",
                            accept=".xlsx",
                            hint="Choose the template the final workbook should follow.",
                        ),
                        html.P(id="basic-validation-template-status", className="govuk-body"),
                    ],
                ),
                build_page_section(
                    "Choose checks to run",
                    [
                        build_checkbox_group(
                            "Validation checks",
                            "basic-validation-check-selection",
                            CHECK_OPTIONS,
                            value=selected_checks,
                            hint="All four checks are selected by default. Clear any checks you do not want to run.",
                        ),
                        html.P(
                            f"{len(selected_checks)} of {len(CHECK_OPTIONS)} checks selected.",
                            id="basic-validation-selection-summary",
                            className="govuk-body",
                        ),
                    ],
                ),
                build_action_group(
                    [build_primary_button("Start validation", element_id="basic-validation-start")]
                ),
                html.Div(
                    [
                        build_progress_indicator(
                            "Preparing validation",
                            value=0,
                            element_id="basic-validation-progress",
                        ),
                        dcc.Interval(
                            id="basic-validation-progress-tick",
                            interval=300,
                            n_intervals=0,
                            disabled=True,
                        ),
                    ],
                    id="basic-validation-progress-region",
                    hidden=True,
                    **{"aria-live": "polite"},
                ),
                dcc.Store(id="basic-validation-job", storage_type="memory"),
                dcc.Store(id="basic-validation-result-store", storage_type="memory"),
                dcc.Download(id="basic-validation-download"),
                html.Div(id="basic-validation-results"),
            ],
            className="govuk-grid-column-full",
        ),
        className="govuk-grid-row",
    )


def register_basic_validation_callbacks(app) -> None:
    @app.callback(
        Output("basic-validation-final-status", "children"),
        Input("basic-validation-final", "filename"),
    )
    def show_final_filename(filename: str | None):
        return f"Selected file: {filename}" if filename else ""

    @app.callback(
        Output("basic-validation-template-status", "children"),
        Input("basic-validation-template", "filename"),
    )
    def show_template_filename(filename: str | None):
        return f"Selected file: {filename}" if filename else ""

    @app.callback(
        Output("basic-validation-selection-summary", "children"),
        Input("basic-validation-check-selection", "value"),
        State("basic-validation-check-selection", "options"),
    )
    def summarize_selection(selected: list[str] | None, options: list[dict[str, str]] | None):
        total = len(options or [])
        return f"{len(selected or [])} of {total} checks selected."

    @app.callback(
        Output("basic-validation-job", "data"),
        Output("basic-validation-progress-region", "hidden"),
        Output("basic-validation-progress-progress", "value"),
        Output("basic-validation-progress-label", "children"),
        Output("basic-validation-progress-tick", "disabled"),
        Output("basic-validation-results", "children"),
        Output("basic-validation-start", "disabled"),
        Output("basic-validation-final", "contents"),
        Output("basic-validation-final", "filename"),
        Output("basic-validation-template", "contents"),
        Output("basic-validation-template", "filename"),
        Input("basic-validation-start", "n_clicks"),
        State("basic-validation-final", "contents"),
        State("basic-validation-final", "filename"),
        State("basic-validation-template", "contents"),
        State("basic-validation-template", "filename"),
        State("basic-validation-check-selection", "value"),
        prevent_initial_call=True,
    )
    def begin_validation(
        n_clicks: int | None,
        candidate_contents: str | None,
        candidate_filename: str | None,
        template_contents: str | None,
        template_filename: str | None,
        selected_checks: list[str] | None,
    ):
        if not n_clicks:
            raise PreventUpdate
        try:
            job_id = start_basic_validation(
                BasicValidationRequest(
                    candidate_contents=candidate_contents,
                    candidate_filename=candidate_filename,
                    template_contents=template_contents,
                    template_filename=template_filename,
                    selected_checks=tuple(selected_checks or ()),
                )
            )
            job_data = {"job_id": job_id}
        except BasicValidationInputError as exc:
            job_data = {"status": "input_error", "message": str(exc), "field_id": exc.field_id}
        except Exception as exc:
            app.server.logger.warning(
                "Basic workbook validation could not start (%s)", type(exc).__name__
            )
            job_data = {
                "status": "service_error",
                "message": "We could not start validation. Try again. Your uploaded workbooks were removed.",
            }
        return (
            job_data,
            False,
            None,
            "Starting validation",
            False,
            None,
            True,
            None,
            None,
            None,
            None,
        )

    @app.callback(
        Output("basic-validation-progress-progress", "value", allow_duplicate=True),
        Output("basic-validation-progress-label", "children", allow_duplicate=True),
        Output("basic-validation-progress-tick", "disabled", allow_duplicate=True),
        Output("basic-validation-result-store", "data"),
        Output("basic-validation-start", "disabled", allow_duplicate=True),
        Input("basic-validation-progress-tick", "n_intervals"),
        State("basic-validation-job", "data"),
        prevent_initial_call=True,
    )
    def update_progress(tick: int | None, job: dict | None):
        if not job:
            return no_update, no_update, True, no_update, False
        if "job_id" not in job:
            return "100", "Validation complete", True, job, False
        complete, result = get_basic_validation_job(job["job_id"])
        if complete:
            return "100", "Validation complete", True, result, False
        label = (
            "Checking your workbooks"
            if (tick or 0) < 40
            else "This may take a few minutes for large workbooks. Keep this page open."
        )
        return None, label, False, no_update, True

    @app.callback(
        Output("basic-validation-download", "data"),
        Input("basic-validation-download-button", "n_clicks"),
        State("basic-validation-result-store", "data"),
        prevent_initial_call=True,
    )
    def download_results(n_clicks: int | None, result: dict | None):
        if not n_clicks or not result or result.get("status") not in {"passed", "failed", "incomplete"}:
            raise PreventUpdate
        return dcc.send_string(
            _results_csv(result),
            filename=_results_filename(result["candidate_filename"]),
        )

    @app.callback(
        Output("basic-validation-results", "children", allow_duplicate=True),
        Input("basic-validation-result-store", "data"),
        prevent_initial_call=True,
    )
    def render_results(result: dict | None):
        if not result:
            return None
        if result["status"] == "input_error":
            return build_error_summary(
                "There is a problem",
                [
                    {
                        "message": result["message"],
                        "field_id": result["field_id"],
                    }
                ],
            )
        if result["status"] == "service_error":
            return build_notification_banner(
                "Validation could not be completed",
                result["message"],
                kind="failure",
            )

        status = result["status"]
        if status == "passed":
            title = "Validation complete"
            message = "No issues were found in the selected checks."
            kind = "success"
        elif status == "failed":
            title = "Your workbook needs changes"
            message = (
                f"{result['error_count']} issues found. Review the results, "
                "correct the workbook and upload it again."
            )
            kind = "failure"
        else:
            title = "Validation finished with checks not run"
            message = "Review the check statuses and reasons below before you rely on this result."
            kind = "failure"

        outcome_rows = []
        for outcome in result["outcomes"]:
            status_text = {
                "passed": "Passed",
                "issues": "Issues found",
                "warning": "Passed with warnings",
                "not_run": "Not run",
            }[outcome["status"]]
            outcome_rows.append(
                [
                    outcome["label"],
                    status_text,
                    str(outcome["issue_count"]),
                    str(outcome["processed_count"]),
                ]
            )

        finding_rows = [
            [
                CHECK_LABELS.get(event["rule_code"], event["rule_code"]),
                event["sheet_name"] or "",
                event["cell_reference"] or "",
                event["description"],
            ]
            for event in result["events"]
            if event["type"] in {"error", "warning"}
        ]
        not_run_events = [event for event in result["events"] if event["type"] == "not_run"]
        content = [
            build_notification_banner(title, message, kind=kind),
            html.H2(
                f"Results for {result['candidate_filename']}",
                id="basic-validation-results-heading",
                className="govuk-heading-l",
            ),
            build_action_group(
                [
                    build_primary_button(
                        "Download results (CSV)",
                        element_id="basic-validation-download-button",
                    )
                ]
            ),
            build_data_table(
                ["Check", "Status", "Issues", "Cells checked"],
                outcome_rows,
                caption="Validation check results",
            ),
        ]
        if finding_rows:
            content.extend(
                [
                    html.H3("Issues found", className="govuk-heading-m"),
                    build_data_table(
                        ["Check", "Sheet", "Cell", "Details"],
                        finding_rows,
                        caption="Validation issues",
                    ),
                ]
            )
        else:
            content.append(html.P("No validation issues were reported.", className="govuk-body"))
        if not_run_events:
            content.extend(
                [
                    html.H3("Checks not run", className="govuk-heading-m"),
                    html.Ul(
                        [
                            html.Li(
                                f"{CHECK_LABELS.get(event['rule_code'], event['rule_code'])}: "
                                f"{event['description']}"
                            )
                            for event in not_run_events
                        ],
                        className="govuk-list",
                    ),
                ]
            )
        return html.Section(content, **{"aria-labelledby": "basic-validation-results-heading"})
