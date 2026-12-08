"""Upload and check-selection page for basic workbook validation."""

from __future__ import annotations

import csv
from io import StringIO
from pathlib import PurePosixPath, PureWindowsPath
import re

from dash import Input, Output, State, dcc, html, no_update
from dash.exceptions import PreventUpdate

from application.basic_validation import BasicValidationApplication
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationRequest,
)
from components.validation_service import (
    build_action_group,
    build_checkbox_group,
    build_data_table,
    build_error_summary,
    build_feedback_message,
    build_file_upload,
    build_page_heading,
    build_page_section,
    build_primary_button,
    build_progress_region,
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
                event.get("rule_label", event["rule_code"]),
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


def build_basic_validation_form(
    *,
    errors: dict[str, str] | None = None,
    candidate_contents: str | None = None,
    candidate_filename: str | None = None,
    template_contents: str | None = None,
    template_filename: str | None = None,
    selected_checks: list[str] | None = None,
):
    errors = errors or {}
    selected_checks = selected_checks or []
    return html.Div(
        [
            build_page_heading(
                "Basic validation",
                intro="Upload your workbooks and choose checks",
                hint=(
                    "Upload a final Excel workbook and its template. Select one or more of the "
                    "four available checks. The two files must be 100 MB or smaller in total."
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
                        error=errors.get("candidate_upload"),
                        contents=candidate_contents,
                        filename=candidate_filename,
                    ),
                    html.P(id="basic-validation-final-status", className="govuk-body"),
                    build_file_upload(
                        "Excel template",
                        "basic-validation-template",
                        accept=".xlsx",
                        hint="Choose the template the final workbook should follow.",
                        error=errors.get("template_upload"),
                        contents=template_contents,
                        filename=template_filename,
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
                        hint="Select all the checks you want to run.",
                        error=errors.get("checks"),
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
        ],
        id="basic-validation-form-content",
        className="govuk-grid-column-full",
    )


def build_basic_validation_content():
    return html.Div(
        [
            html.Div(id="basic-validation-error-summary"),
            html.Div(id="basic-validation-form", children=build_basic_validation_form()),
            build_progress_region(
                "Preparing validation",
                value=0,
                element_id="basic-validation-progress",
                hidden=True,
            ),
            dcc.Store(id="basic-validation-job", storage_type="memory"),
            dcc.Store(id="basic-validation-result-store", storage_type="memory"),
            dcc.Download(id="basic-validation-download"),
            html.Div(id="basic-validation-results"),
        ],
        className="govuk-grid-row",
    )


def _input_error_field_id(field: str) -> str:
    return {
        "candidate_upload": "basic-validation-final-label-input",
        "template_upload": "basic-validation-template-label-input",
        "checks": "basic-validation-check-selection-option-0",
    }.get(field, "basic-validation-final-label-input")


def _form_with_error(field: str, message: str, **values):
    return build_basic_validation_form(errors={field: message}, **values)


def register_basic_validation_callbacks(
    app,
    validation_api: BasicValidationApplication,
    owner_scope,
) -> None:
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
        Output("basic-validation-error-summary", "children"),
        Output("basic-validation-form", "children"),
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
        request = BasicValidationRequest(
            candidate_contents=candidate_contents,
            candidate_filename=candidate_filename,
            template_contents=template_contents,
            template_filename=template_filename,
            selected_checks=tuple(selected_checks or ()),
        )
        try:
            job_id = validation_api.start(owner_scope(), request)
        except BasicValidationInputError as exc:
            summary = build_error_summary(
                "There is a problem",
                [{"message": str(exc), "field_id": _input_error_field_id(exc.field)}],
                element_id="basic-validation-error-summary-component",
            )
            return (
                None, True, None, "", True, None, False,
                no_update, no_update, no_update, no_update,
                summary,
                _form_with_error(
                    exc.field,
                    str(exc),
                    candidate_contents=candidate_contents,
                    candidate_filename=candidate_filename,
                    template_contents=template_contents,
                    template_filename=template_filename,
                    selected_checks=selected_checks,
                ),
            )
        except BasicValidationBusyError:
            return (
                None, True, None, "", True,
                build_feedback_message(
                    "Validation already in progress",
                    "Wait until your current validation has finished before starting another one.",
                    inset=True,
                ),
                False, no_update, no_update, no_update, no_update, None, no_update,
            )
        except Exception as exc:
            app.server.logger.warning(
                "Basic workbook validation could not start (%s)", type(exc).__name__
            )
            return (
                None, True, None, "", True,
                build_feedback_message(
                    "Validation could not be started",
                    "Try again. If the problem continues, report it using the link at the bottom of this page.",
                    inset=True,
                ),
                False, no_update, no_update, no_update, no_update, None, no_update,
            )
        return (
            {"job_id": job_id}, False, None, "Starting validation", False, None, True,
            None, None, None, None, None, no_update,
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
        complete, result = validation_api.poll(owner_scope(), job["job_id"])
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
        if result["status"] == "service_error":
            return build_feedback_message(
                "Validation could not be completed",
                result["message"],
                inset=True,
            )

        status = result["status"]
        if status == "passed":
            title = "Validation complete"
            message = "No issues were found in the selected checks."
        elif status == "failed":
            title = "Your workbook needs changes"
            message = (
                f"{result['error_count']} issues found. Review the results, "
                "correct the workbook and upload it again."
            )
        else:
            title = "Validation finished with checks not run"
            message = "Review the check statuses and reasons below before you rely on this result."

        outcome_rows = []
        for outcome in result["outcomes"]:
            status_text = {
                "passed": "Passed",
                "issues": "Issues found",
                "warning": "Passed with warnings",
                "not_run": "Not run",
            }[outcome["status"]]
            outcome_rows.append(
                [outcome["label"], status_text, str(outcome["issue_count"]), str(outcome["processed_count"])]
            )

        finding_rows = [
            [
                event.get("rule_label", event["rule_code"]),
                event["sheet_name"] or "",
                event["cell_reference"] or "",
                event["description"],
            ]
            for event in result["events"]
            if event["type"] in {"error", "warning"}
        ]
        not_run_events = [event for event in result["events"] if event["type"] == "not_run"]
        content = [
            build_feedback_message(title, message),
            html.H3(
                f"Results for {result['candidate_filename']}",
                id="basic-validation-results-heading",
                className="govuk-heading-l",
            ),
            build_action_group(
                [build_primary_button("Download results (CSV)", element_id="basic-validation-download-button")]
            ),
            build_data_table(
                ["Check", "Status", "Issues", "Cells checked"],
                outcome_rows,
                caption="Validation check results",
                first_column_is_row_header=True,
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
                        first_column_is_row_header=True,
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
                f"{event.get('rule_label', event['rule_code'])}: "
                                f"{event['description']}"
                            )
                            for event in not_run_events
                        ],
                        className="govuk-list",
                    ),
                ]
            )
        return html.Section(content, **{"aria-labelledby": "basic-validation-results-heading"})
