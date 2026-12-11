"""Export helpers for completed validation results."""

from __future__ import annotations

from dataclasses import asdict
from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
import re

from openpyxl import Workbook
from openpyxl.styles import Font

from application.basic_validation_models import BasicValidationResult
from application.validation_findings import format_rule_findings


_STATUS_LABELS = {
    "passed": "Passed",
    "issues": "Issues found",
    "warning": "Passed with warnings",
    "not_run": "Not run",
}
_SHEET_TITLES = {
    "formula_difference": "Formula differences",
    "sheet_structure": "Structure differences",
    "formula_error": "Formula errors",
    "unexpected_formula": "Unexpected formulas",
}


def build_results_xlsx(result: BasicValidationResult) -> bytes:
    """Create an Excel workbook with an overview and a worksheet per check."""
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Summary"
    _append_rows(summary, [
        ["Validation results", ""],
        ["Final workbook", result.candidate_filename],
        ["Template", result.template_filename],
        ["Overall status", result.status.replace("_", " ").capitalize()],
        ["Issues found", result.error_count],
        ["Warnings", result.warning_count],
        [],
        ["Check", "Status", "Issues", "Items checked"],
    ])
    for outcome in result.outcomes:
        summary.append([
            outcome.label,
            _STATUS_LABELS.get(outcome.status, "Not run"),
            outcome.issue_count,
            outcome.processed_count,
        ])

    for outcome in result.outcomes:
        title = _SHEET_TITLES.get(outcome.rule_code, outcome.label[:31])[:31]
        sheet = workbook.create_sheet(title=title)
        sheet.append(["Check", outcome.label])
        sheet.append(["Status", _STATUS_LABELS.get(outcome.status, "Not run")])
        sheet.append(["Issues", outcome.issue_count])
        sheet.append(["Items checked", outcome.processed_count])
        sheet.append([])

        events = [asdict(event) for event in result.events if event.rule_code == outcome.rule_code]
        findings = [event for event in events if event["type"] in {"error", "warning"}]
        if outcome.rule_code == "formula_error":
            findings.extend(
                event for event in events
                if event["type"] == "not_run" and event.get("sheet_name") and event.get("cell_reference")
            )
        headers, rows = format_rule_findings(outcome.rule_code, findings)
        sheet.append(headers)
        for row in rows:
            sheet.append(row)

        other_not_run = [
            event for event in events
            if event["type"] == "not_run"
            and not (outcome.rule_code == "formula_error" and event.get("sheet_name") and event.get("cell_reference"))
        ]
        if other_not_run:
            sheet.append([])
            sheet.append(["Why this check was not run"])
            for event in other_not_run:
                sheet.append([event.get("description") or "This check could not be run."])
        elif not findings:
            sheet.append([f"No issues were found for {result.candidate_filename}."])

    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2" if sheet.title == "Summary" else "A6"
        if sheet.title == "Summary":
            sheet.auto_filter.ref = f"A8:D{max(8, sheet.max_row)}"
        else:
            header_row = 6
            sheet.auto_filter.ref = f"A{header_row}:{_column_letter(sheet.max_column)}{max(header_row, sheet.max_row)}"
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for column in sheet.columns:
            letter = column[0].column_letter
            width = min(60, max(14, max((len(str(cell.value or "")) for cell in column), default=0) + 2))
            sheet.column_dimensions[letter].width = width
        for row in sheet.iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    # Workbook-provided text (including formula strings) is report data.
                    cell.data_type = "s"

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_results_filename(candidate_filename: str) -> str:
    """Return a safe XLSX filename based on the uploaded workbook name."""
    basename = PureWindowsPath(candidate_filename).name
    basename = PurePosixPath(basename).name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", PureWindowsPath(basename).stem).strip(".-")
    return f"{stem or 'workbook'}-validation-results.xlsx"


def _append_rows(sheet, rows):
    for row in rows:
        sheet.append(row)


def _column_letter(number: int) -> str:
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters or "A"
