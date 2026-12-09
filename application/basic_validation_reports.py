"""Export helpers for completed basic validation results."""

from __future__ import annotations

import csv
from io import StringIO
from pathlib import PurePosixPath, PureWindowsPath
import re

from application.basic_validation_models import BasicValidationResult


def build_results_csv(result: BasicValidationResult) -> str:
    """Create a CSV export of check outcomes and findings."""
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
    for outcome in result.outcomes:
        write_row(
            [
                "Check",
                outcome.label,
                status_labels[outcome.status],
                outcome.issue_count,
                outcome.processed_count,
            ]
        )
    for event in result.events:
        event_status = {
            "error": "Issue found",
            "warning": "Warning",
            "not_run": "Not run",
        }[event.type]
        write_row(
            [
                "Finding",
                event.rule_label or event.rule_code,
                event_status,
                "",
                "",
                event.sheet_name or "",
                event.cell_reference or "",
                event.description,
                event.actual_value or "",
                event.expected_value or "",
            ]
        )
    return output.getvalue()


def build_results_filename(candidate_filename: str) -> str:
    """Return a safe results filename based on the uploaded workbook name."""
    basename = PureWindowsPath(candidate_filename).name
    basename = PurePosixPath(basename).name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", PureWindowsPath(basename).stem).strip(".-")
    return f"{stem or 'workbook'}-validation-results.csv"


def _safe_csv_value(value: object) -> object:
    """Prevent workbook-provided text from being interpreted as a spreadsheet formula."""
    if isinstance(value, str) and value.lstrip(" \t\r\n")[:1] in {"=", "+", "-", "@"}:
        return f"'{value}"
    return value
