from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO
from zipfile import BadZipFile

if TYPE_CHECKING:
    from pandas import DataFrame


class InvalidWorkbookError(ValueError):
    """A file could not be opened as an XLSX workbook."""


def validate_workbooks(
    template: str | Path | BinaryIO,
    final: str | Path | BinaryIO,
) -> DataFrame:
    """Compare a final XLSX workbook with its template and return the issues."""
    from pandas import DataFrame

    issues = []

    def report(sheet, category, description, cell=None):
        issues.append({"Sheet_Cd": sheet, "Cell_Cd": cell,
                       "Error_Category": category, "Error_Desc": description})

    templates = _scan_workbook(template, "template", capture_cached_values=False)
    finals = _scan_workbook(final, "final", capture_cached_values=True)

    for name in dict.fromkeys((*templates, *finals)):
        if name not in templates or name not in finals:
            if not any(marker in name for marker in ("Dict_", "CLEAR_SHEET", "Changes Log")):
                missing_from = "template" if name not in templates else "final workbook"
                report(name, "Missing Sheet", f"Worksheet '{name}' is missing from the {missing_from}.")
            continue

        template_size, template_formulas, _ = templates[name]
        final_size, final_formulas, _ = finals[name]
        if template_size != final_size:
            report(name, "Structure Discrepancy",
                   f"Template has {template_size[0]} rows and {template_size[1]} columns. "
                   f"Final workbook has {final_size[0]} rows and {final_size[1]} columns.")
        for cell in dict.fromkeys((*template_formulas, *final_formulas)):
            expected = template_formulas.get(cell)
            actual = final_formulas.get(cell)
            if expected != actual:
                report(name, "Formula Difference",
                       f"Template formula: {expected or 'none'}. Final formula: {actual or 'none'}.", cell)

    for name, (_, _, cached_issues) in finals.items():
        for cell, category, description in cached_issues:
            report(name, category, description, cell)

    return DataFrame.from_records(issues, columns=["Sheet_Cd", "Cell_Cd", "Error_Category", "Error_Desc"])


def _scan_workbook(source, label, *, capture_cached_values):
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException
    from openpyxl.worksheet._reader import WorkSheetParser

    class WorkbookParser(WorkSheetParser):
        def parse_cell(self, element):
            cell = super().parse_cell(element)
            if capture_cached_values and cell["data_type"] == "f":
                # Keep openpyxl's decoding for both the formula and its saved result.
                # Reset the inferred column so cells without an explicit address work as well.
                column = self.col_counter
                if element.get("r") is None:
                    self.col_counter -= 1
                self.data_only = True
                try:
                    cell["cached"] = super().parse_cell(element)
                finally:
                    self.data_only = False
                    self.col_counter = column
            return cell

    try:
        if not isinstance(source, (str, Path)):
            source.seek(0)
        with closing(load_workbook(source, keep_links=False, read_only=True)) as workbook:
            results = {}
            for sheet in workbook.worksheets:
                # Use the sparse XML rows before openpyxl pads them with blank cells.
                with sheet._get_source() as stream:
                    parser = WorkbookParser(
                        stream, sheet._shared_strings, epoch=workbook.epoch,
                        date_formats=workbook._date_formats, timedelta_formats=workbook._timedelta_formats,
                    )
                    results[sheet.title] = _scan_sheet(
                        parser.parse(), capture_cached_values=capture_cached_values,
                        check_references=capture_cached_values and sheet.title.startswith("fOut_"),
                    )
            return results
    except (BadZipFile, InvalidFileException, KeyError, OSError, SyntaxError, ValueError) as exc:
        raise InvalidWorkbookError(
            f"The {label} workbook could not be read. Choose a valid XLSX file."
        ) from exc


def _scan_sheet(rows, *, capture_cached_values, check_references):
    from openpyxl.utils import get_column_letter

    last_row = last_column = last_cached_row = 0
    formulas = {}
    errors = []
    reference_column = None
    reference_rows = {}
    for row_number, cells in rows:
        for cell in cells:
            value = cell["value"]
            column = cell["column"]
            if _has_value(value):
                last_row = max(last_row, row_number)
                last_column = max(last_column, column)
            if cell["data_type"] == "f":
                formula = value if isinstance(value, str) else (getattr(value, "text", None), dict(value))
                formulas[f"{get_column_letter(column)}{row_number}"] = formula

            if not capture_cached_values:
                continue
            cached = cell.get("cached", cell)
            saved_value = cached["value"]
            if cached["data_type"] == "e":
                coordinate = f"{get_column_letter(column)}{row_number}"
                errors.append((coordinate, "Formula Error", f"Excel reports {saved_value}."))
            if not check_references or not _has_value(saved_value):
                continue
            last_cached_row = max(last_cached_row, row_number)
            if row_number == 2 and reference_column is None and saved_value == "Reference":
                reference_column = column
            elif row_number >= 3 and column == reference_column:
                reference_rows[row_number] = saved_value

    if reference_column is not None:
        column_letter = get_column_letter(reference_column)
        errors.extend(
            (f"{column_letter}{row}", "Missing Reference", "Enter a value in the Reference column.")
            for row in range(4, last_cached_row + 1) if row not in reference_rows
        )
        references = defaultdict(list)
        for row, value in reference_rows.items():
            references[value].append(row)
        errors.extend(
            (", ".join(f"{column_letter}{row}" for row in duplicates),
             "Duplicate Reference", f"Reference {value!r} appears more than once.")
            for value, duplicates in references.items() if len(duplicates) > 1
        )
    return (last_row, last_column), formulas, errors


def _has_value(value):
    return value is not None and (not isinstance(value, str) or bool(value.strip()))
