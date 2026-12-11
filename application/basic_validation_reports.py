"""Export helpers for completed validation results."""

from __future__ import annotations

from dataclasses import asdict
from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
import re
from typing import Iterable

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

from application.basic_validation_models import BasicValidationFinding, BasicValidationResult
from application.validation_findings import iter_rule_finding_rows, rule_finding_headers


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
    """Create an Excel workbook while streaming rows to keep export memory bounded."""
    workbook = Workbook(write_only=True)
    output = BytesIO()

    summary = workbook.create_sheet(title="Summary")
    summary.freeze_panes = "A2"
    summary_widths: dict[int, int] = {}
    summary_rows = [
        ["Validation results", ""],
        ["Final workbook", result.candidate_filename],
        ["Template", result.template_filename],
        ["Overall status", result.status.replace("_", " ").capitalize()],
        ["Issues found", result.error_count],
        ["Warnings", result.warning_count],
        [],
        ["Check", "Status", "Issues", "Items checked"],
    ]
    summary_row_count = 0
    for index, row in enumerate(summary_rows, start=1):
        _append_excel_row(summary, row, summary_widths, bold=index == 1)
        summary_row_count += 1
    for outcome in result.outcomes:
        _append_excel_row(
            summary,
            [
                outcome.label,
                _STATUS_LABELS.get(outcome.status, "Not run"),
                outcome.issue_count,
                outcome.processed_count,
            ],
            summary_widths,
        )
        summary_row_count += 1
    _set_column_widths(summary, summary_widths)
    summary.auto_filter.ref = f"A8:D{max(8, summary_row_count)}"

    for outcome in result.outcomes:
        title = _SHEET_TITLES.get(outcome.rule_code, outcome.label[:31])[:31]
        sheet = workbook.create_sheet(title=title)
        sheet.freeze_panes = "A6"
        widths: dict[int, int] = {}
        row_count = 0
        for row in (
            ["Check", outcome.label],
            ["Status", _STATUS_LABELS.get(outcome.status, "Not run")],
            ["Issues", outcome.issue_count],
            ["Items checked", outcome.processed_count],
            [],
            rule_finding_headers(outcome.rule_code),
        ):
            _append_excel_row(sheet, row, widths, bold=row_count == 0)
            row_count += 1

        has_findings = False
        for row in iter_rule_finding_rows(
            outcome.rule_code,
            _finding_dicts_for_sheet(result.events, outcome.rule_code),
        ):
            _append_excel_row(sheet, row, widths)
            row_count += 1
            has_findings = True

        other_not_run = (
            event
            for event in result.events
            if event.rule_code == outcome.rule_code
            and event.type == "not_run"
            and not (
                outcome.rule_code == "formula_error"
                and event.sheet_name
                and event.cell_reference
            )
        )
        first_not_run = next(other_not_run, None)
        if first_not_run is not None:
            _append_excel_row(sheet, [], widths)
            _append_excel_row(sheet, ["Why this check was not run"], widths)
            row_count += 2
            _append_excel_row(
                sheet,
                [first_not_run.description or "This check could not be run."],
                widths,
            )
            row_count += 1
            for event in other_not_run:
                _append_excel_row(
                    sheet,
                    [event.description or "This check could not be run."],
                    widths,
                )
                row_count += 1
        elif not has_findings:
            _append_excel_row(
                sheet,
                [f"No issues were found for {result.candidate_filename}."],
                widths,
            )
            row_count += 1

        _set_column_widths(sheet, widths)
        sheet.auto_filter.ref = (
            f"A6:{_column_letter(len(rule_finding_headers(outcome.rule_code)))}{max(6, row_count)}"
        )

    workbook.save(output)
    return output.getvalue()


def _finding_dicts_for_sheet(
    events: Iterable[BasicValidationFinding],
    rule_code: str,
):
    for event in events:
        if event.rule_code != rule_code:
            continue
        if event.type in {"error", "warning"} or (
            rule_code == "formula_error"
            and event.type == "not_run"
            and event.sheet_name
            and event.cell_reference
        ):
            yield asdict(event)


def _append_excel_row(sheet, values: list, widths: dict[int, int], *, bold: bool = False) -> None:
    cells = []
    for column_index, value in enumerate(values, start=1):
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            # Workbook-provided text (including formula strings) is report data.
            cell.data_type = "s"
        if bold:
            cell.font = Font(bold=True)
        cells.append(cell)
        width = min(60, max(14, len(str(value or "")) + 2))
        widths[column_index] = max(widths.get(column_index, 14), width)
    sheet.append(cells)


def _set_column_widths(sheet, widths: dict[int, int]) -> None:
    for column_index, width in widths.items():
        sheet.column_dimensions[_column_letter(column_index)].width = width


def build_results_filename(candidate_filename: str) -> str:
    """Return a safe XLSX filename based on the uploaded workbook name."""
    basename = PureWindowsPath(candidate_filename).name
    basename = PurePosixPath(basename).name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", PureWindowsPath(basename).stem).strip(".-")
    return f"{stem or 'workbook'}-validation-results.xlsx"


def _column_letter(number: int) -> str:
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters or "A"
