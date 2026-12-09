"""Upload and check-selection page for basic workbook validation."""

from __future__ import annotations

from dash import dcc, html

from components.validation_service import (
    build_action_group,
    build_checkbox_group,
    build_file_upload,
    build_page_heading,
    build_page_grid,
    build_page_section,
    build_primary_button,
    build_progress_region,
)
from application.basic_validation_models import DEFAULT_BASIC_CHECKS


CHECK_LABELS = (
    "Formula difference",
    "Structure difference",
    "Formula error",
    "Unexpected formula",
)
CHECK_OPTIONS = [
    {"label": label, "value": check_id}
    for check_id, label in zip(DEFAULT_BASIC_CHECKS, CHECK_LABELS, strict=True)
]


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
                    build_file_upload(
                        "Excel template",
                        "basic-validation-template",
                        accept=".xlsx",
                        hint="Choose the template the final workbook should follow.",
                        error=errors.get("template_upload"),
                        contents=template_contents,
                        filename=template_filename,
                    ),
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
    )


def build_basic_validation_content():
    return build_page_grid(
        [
            html.Div(id="basic-validation-error-summary"),
            html.Div(id="basic-validation-form", children=build_basic_validation_form()),
            build_progress_region(
                "Preparing validation",
                value=0,
                element_id="basic-validation-progress",
                interval_enabled=True,
                hidden=True,
                cancel_button_id="basic-validation-cancel",
            ),
            dcc.Store(id="basic-validation-job", storage_type="session"),
            dcc.Store(id="basic-validation-result-store", storage_type="memory"),
            dcc.Download(id="basic-validation-download"),
            html.Div(id="basic-validation-results"),
        ]
    )
