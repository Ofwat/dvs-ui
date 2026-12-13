"""DataPrepKit adapter for the basic workbook checks."""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from io import BytesIO
import os
import posixpath
import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree as ET
import zlib

from openpyxl.utils.cell import range_boundaries
from application.basic_validation_models import (
    BasicCheckOutcome,
    BasicValidationFieldError,
    BasicValidationFinding,
    BasicValidationInputError,
    BasicValidationStage,
    BasicValidationRequest,
    BasicValidationResult,
    RUNNING_CHECKS,
)
from services.validation_tempdirs import OWNER_PID_FILENAME


MAX_WORKBOOK_BYTES = 100 * 1024 * 1024
MAX_PACKAGE_ENTRIES = 10_000
MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_PART_BYTES = 128 * 1024 * 1024
MAX_WORKBOOK_XML_BYTES = 16 * 1024 * 1024
MAX_PACKAGE_METADATA_BYTES = 16 * 1024 * 1024
# DataPrepKit's read-only formula comparison reopens worksheets for individual
# coordinates. Keep moderately sized workbooks in memory to avoid multiplying
# that I/O cost across large worksheet ranges.
MAX_IN_MEMORY_CELLS_PER_WORKBOOK = 350_000
# Keep pathological but valid spreadsheets inside a predictable worker budget.
MAX_CELLS_SCANNED = 1_000_000
SPARSE_DIMENSION_MIN_AREA = 250_000
SPARSE_DIMENSION_RATIO = 10
EXCEL_ERROR_TOKENS = ["#DIV/0!", "#N/A", "#NAME?", "#REF!", "#VALUE!", "#NUM!", "#NULL!"]
_SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_XML_DECLARATION_MARKERS = (b"<!DOCTYPE", b"<!ENTITY")

CHECK_LABELS = {
    "formula_difference": "Formula difference",
    "sheet_structure": "Structure difference",
    "formula_error": "Formula error",
    "unexpected_formula": "Unexpected formula",
}


def _decode_upload(
    contents: str | None,
    filename: str | None,
    label: str,
    field: str,
) -> bytes:
    if not isinstance(filename, str) or not filename:
        raise BasicValidationInputError(f"Choose the {label}.", field)
    if (
        len(filename) > 255
        or any(ord(character) < 32 or ord(character) == 127 for character in filename)
        or "/" in filename
        or "\\" in filename
    ):
        raise BasicValidationInputError(f"Choose a valid filename for the {label}.", field)
    if not filename.casefold().endswith(".xlsx"):
        raise BasicValidationInputError(f"The {label} must have a .xlsx extension.", field)
    if not isinstance(contents, str) or not contents:
        raise BasicValidationInputError(f"Choose the {label}.", field)
    header, separator, payload = contents.partition(",")
    if not separator or ";base64" not in header.casefold():
        raise BasicValidationInputError(f"The {label} could not be read. Choose it again.", field)
    if len(payload) > ((MAX_WORKBOOK_BYTES + 2) // 3) * 4:
        raise BasicValidationInputError("Each Excel workbook must be 100 MB or smaller.", field)
    try:
        workbook_bytes = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise BasicValidationInputError(f"The {label} could not be read. Choose it again.", field) from None
    if not workbook_bytes:
        raise BasicValidationInputError(f"The {label} is empty.", field)
    if len(workbook_bytes) > MAX_WORKBOOK_BYTES:
        raise BasicValidationInputError("Each Excel workbook must be 100 MB or smaller.", field)
    return workbook_bytes


def _contains_unsafe_xml_declaration(package: ZipFile, entry_name: str) -> bool:
    """Scan XML in bounded chunks so entity declarations cannot amplify parsing memory."""
    carry = b""
    marker_size = max(map(len, _XML_DECLARATION_MARKERS))
    with package.open(entry_name) as stream:
        while True:
            chunk = stream.read(64 * 1024)
            if not chunk:
                return False
            searchable = carry + chunk
            uppercase = searchable.upper()
            if any(marker in uppercase for marker in _XML_DECLARATION_MARKERS):
                return True
            carry = searchable[-(marker_size - 1):]


def _validate_xlsx_container(
    workbook_bytes: bytes,
    label: str,
    field: str,
    *,
    scan_all_xml: bool = True,
) -> None:
    """Reject files with an .xlsx name that are not readable XLSX packages."""
    try:
        with ZipFile(BytesIO(workbook_bytes)) as package:
            entries = package.infolist()
            if len(entries) > MAX_PACKAGE_ENTRIES:
                raise BasicValidationInputError(
                    f"The {label} contains too many workbook parts to process safely.", field
                )
            total_size = 0
            names: set[str] = set()
            for entry in entries:
                if entry.filename in names:
                    raise BasicValidationInputError(
                        f"The {label} contains duplicate workbook parts and could not be opened.", field
                    )
                names.add(entry.filename)
                total_size += entry.file_size
                if (
                    entry.file_size > MAX_PART_BYTES
                    or total_size > MAX_UNCOMPRESSED_BYTES
                    or (entry.file_size and not entry.compress_size)
                    or (entry.compress_size and entry.file_size / entry.compress_size > 1000)
                ):
                    raise BasicValidationInputError(
                        f"The {label} is too large to process safely.", field
                    )
            for required_part in ("[Content_Types].xml", "xl/workbook.xml", "xl/_rels/workbook.xml.rels"):
                part_info = package.getinfo(required_part)
                if part_info.file_size > MAX_PACKAGE_METADATA_BYTES:
                    raise BasicValidationInputError(
                        f"The {label} package metadata is too large to process safely.", field
                    )
            if package.getinfo("xl/workbook.xml").file_size > MAX_WORKBOOK_XML_BYTES:
                raise BasicValidationInputError(
                    f"The {label} workbook structure is too large to process safely.", field
                )
            xml_parts = [
                entry.filename
                for entry in entries
                if entry.filename.casefold().endswith((".xml", ".rels", ".vml"))
            ]
            parts_to_scan = (
                xml_parts
                if scan_all_xml
                else [
                    part
                    for part in (
                        "[Content_Types].xml",
                        "xl/workbook.xml",
                        "xl/_rels/workbook.xml.rels",
                    )
                    if part in names
                ]
            )
            for part in parts_to_scan:
                if _contains_unsafe_xml_declaration(package, part):
                    raise BasicValidationInputError(
                        f"The {label} contains unsupported XML declarations and cannot be processed safely.",
                        field,
                    )
            ET.fromstring(package.read("xl/workbook.xml"))
            ET.fromstring(package.read("xl/_rels/workbook.xml.rels"))
    except (BadZipFile, KeyError, ET.ParseError, OSError, RuntimeError, EOFError, zlib.error):
        raise BasicValidationInputError(
            f"The {label} is not a valid Excel workbook. Choose a valid .xlsx file.",
            field,
        ) from None


@dataclass(frozen=True)
class _WorkbookProfile:
    sheet_names: tuple[str, ...]
    stored_cell_count: int
    has_inflated_sparse_range: bool
    input_colours: tuple[str, ...] = ()


def _inspect_workbook(
    workbook_bytes: bytes,
    *,
    collect_input_colours: bool = False,
) -> _WorkbookProfile:
    """Read sheet names, stored-cell counts and optional input fills in one ZIP pass."""
    main = f"{{{_SHEET_NS}}}"
    with ZipFile(BytesIO(workbook_bytes)) as package:
        workbook = ET.fromstring(package.read("xl/workbook.xml"))
        relationships = ET.fromstring(package.read("xl/_rels/workbook.xml.rels"))
        targets = {
            relationship.get("Id"): relationship.get("Target")
            for relationship in relationships.findall(f"{{{_PACKAGE_REL_NS}}}Relationship")
            if relationship.get("TargetMode") != "External"
        }
        sheets = workbook.find(f"{main}sheets")
        if sheets is None:
            raise ValueError("The workbook has no worksheets.")
        sheet_names = tuple(sheet.get("name", "") for sheet in sheets)

        style_colours: list[str | None] = []
        if collect_input_colours:
            styles = ET.fromstring(package.read("xl/styles.xml"))
            fills_node = styles.find(f"{main}fills")
            cell_xfs_node = styles.find(f"{main}cellXfs")
            fill_colours: list[str | None] = []
            for fill in fills_node if fills_node is not None else ():
                pattern = fill.find(f"{main}patternFill")
                foreground = pattern.find(f"{main}fgColor") if pattern is not None else None
                rgb = foreground.get("rgb", "") if foreground is not None else ""
                if pattern is None or pattern.get("patternType") != "solid" or not rgb:
                    fill_colours.append(None)
                    continue
                rgb = rgb[-6:].upper()
                fill_colours.append(f"#{rgb}" if len(rgb) == 6 and rgb != "FFFFFF" else None)

            for style in cell_xfs_node if cell_xfs_node is not None else ():
                try:
                    fill_id = int(style.get("fillId", "0"))
                except ValueError:
                    style_colours.append(None)
                    continue
                style_colours.append(
                    fill_colours[fill_id] if fill_id < len(fill_colours) else None
                )

        total_cell_count = 0
        has_inflated_sparse_range = False
        input_colours: set[str] = set()
        for sheet in sheets:
            target = targets.get(sheet.get(f"{{{_REL_NS}}}id"))
            if not target:
                continue
            worksheet_path = posixpath.normpath(
                target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
            )
            if not worksheet_path.startswith("xl/"):
                raise ValueError("The workbook contains an invalid worksheet reference.")

            dimension_ref = "A1"
            stored_cell_count = 0
            with package.open(worksheet_path) as worksheet_xml:
                for _, element in ET.iterparse(worksheet_xml, events=("end",)):
                    if element.tag == f"{main}dimension":
                        dimension_ref = element.get("ref", "A1")
                        element.clear()
                    elif element.tag == f"{main}c":
                        stored_cell_count += 1
                        if collect_input_colours:
                            try:
                                style_id = int(element.get("s", "0"))
                            except ValueError:
                                style_id = -1
                            colour = (
                                style_colours[style_id]
                                if 0 <= style_id < len(style_colours)
                                else None
                            )
                            if colour:
                                has_value = (
                                    element.find(f"{main}f") is not None
                                    or element.find(f"{main}is") is not None
                                    or (
                                        (value := element.find(f"{main}v")) is not None
                                        and value.text not in (None, "")
                                    )
                                )
                                if not has_value:
                                    input_colours.add(colour)
                        element.clear()
                        if (
                            not collect_input_colours
                            and total_cell_count + stored_cell_count > MAX_CELLS_SCANNED
                        ):
                            return _WorkbookProfile(
                                sheet_names,
                                MAX_CELLS_SCANNED + 1,
                                has_inflated_sparse_range,
                            )

            min_column, min_row, max_column, max_row = range_boundaries(dimension_ref)
            dimension_area = (max_column - min_column + 1) * (max_row - min_row + 1)
            if (
                dimension_area >= SPARSE_DIMENSION_MIN_AREA
                and dimension_area >= max(1, stored_cell_count) * SPARSE_DIMENSION_RATIO
            ):
                has_inflated_sparse_range = True
            total_cell_count += stored_cell_count
    return _WorkbookProfile(
        sheet_names,
        total_cell_count,
        has_inflated_sparse_range,
        tuple(sorted(input_colours)),
    )


def _template_input_colours(template_bytes: bytes) -> list[str]:
    """Infer input colours from stored blank, solid-RGB cells in an XLSX package."""
    return list(_inspect_workbook(template_bytes, collect_input_colours=True).input_colours)


def _validation_config(
    selected_checks: set[str],
    input_colours: list[str],
    *,
    read_only: bool,
) -> dict[str, Any]:
    checks = [
        {
            "rule_code": "sheet_structure",
            "enabled": "sheet_structure" in selected_checks,
            "scope": "overlapping_sheets",
        },
        {
            "rule_code": "formula_difference",
            "enabled": "formula_difference" in selected_checks,
            "scope": "overlapping_sheets",
            "options": {"whitespace_policy": "normalised"},
        },
        {
            "rule_code": "formula_error",
            "enabled": "formula_error" in selected_checks,
            "scope": "all_sheets",
            "options": {"error_tokens": EXCEL_ERROR_TOKENS},
        },
        {
            "rule_code": "unexpected_formula",
            "enabled": "unexpected_formula" in selected_checks and bool(input_colours),
            "scope": "all_sheets",
            "options": {"fill_colors": input_colours, "tolerance_percent": 0},
        },
    ]
    return {
        "config_version": "1",
        "profile_name": "basic-validation",
        "comparison": {
            "case_sensitive": False,
            "accent_sensitive": True,
            "trim_whitespace": True,
            "collapse_internal_whitespace": False,
            "empty_string_is_null": True,
            "null_tokens": [],
            "collation_name": "mssql_case_insensitive",
        },
        "sheet_policy": {},
        "workbook_checks": [check for check in checks if check["rule_code"] in selected_checks],
        "runtime": {
            "max_cells_scanned": MAX_CELLS_SCANNED,
            "read_only": read_only,
            "macro_policy": "reject",
            "missing_formula_cache_action": "not_run",
        },
    }


def _shape_label(rows: int, columns: int) -> str:
    row_label = "row" if rows == 1 else "rows"
    column_label = "column" if columns == 1 else "columns"
    return f"{rows} {row_label}, {columns} {column_label}"


def _shape_change_description(actual: dict[str, int], expected: dict[str, int]) -> str:
    changes = []
    for dimension, label in (("max_row", "row"), ("max_column", "column")):
        difference = actual[dimension] - expected[dimension]
        if not difference:
            continue
        count = abs(difference)
        plural = "s" if count != 1 else ""
        action = "added" if difference > 0 else "removed"
        verb = "were" if count != 1 else "was"
        changes.append(f"{count} {label}{plural} {verb} {action}")
    return " and ".join(changes).capitalize() + "." if changes else "Worksheet dimensions differ."


def _workbook_scan_profile(workbook_bytes: bytes) -> tuple[int, bool]:
    """Return total stored cells and whether any sheet has an inflated sparse range."""
    profile = _inspect_workbook(workbook_bytes)
    return profile.stored_cell_count, profile.has_inflated_sparse_range


def _should_use_in_memory_mode(candidate_bytes: bytes, template_bytes: bytes) -> bool:
    """Choose DataPrepKit's in-memory workbook mode for manageable cell counts.

    DataPrepKit's read-only formula comparison seeks cells by coordinate, which
    repeatedly reparses worksheets. Keep moderate workbooks in memory and reserve
    read-only mode for workbooks above the existing per-workbook cell limit.
    """
    profiles = _workbook_profiles_within_limits(candidate_bytes, template_bytes)
    return all(
        cell_count <= MAX_IN_MEMORY_CELLS_PER_WORKBOOK
        for cell_count, _is_sparse in profiles
    )


def _workbook_profiles_within_limits(
    candidate_bytes: bytes,
    template_bytes: bytes,
) -> tuple[tuple[int, bool], tuple[int, bool]]:
    profiles = (
        _workbook_scan_profile(candidate_bytes),
        _workbook_scan_profile(template_bytes),
    )
    for profile, label, field in zip(
        profiles,
        ("final Excel workbook", "Excel template"),
        ("candidate_upload", "template_upload"),
    ):
        if profile[0] > MAX_CELLS_SCANNED:
            raise BasicValidationInputError(
                f"The {label} contains too many populated cells to process safely. "
                f"Each workbook must have no more than {MAX_CELLS_SCANNED:,} populated cells.",
                field,
            )
    return profiles


def _validate_workbook_profiles(
    candidate_profile: _WorkbookProfile,
    template_profile: _WorkbookProfile,
) -> tuple[tuple[int, bool], tuple[int, bool]]:
    profiles = tuple(
        (profile.stored_cell_count, profile.has_inflated_sparse_range)
        for profile in (candidate_profile, template_profile)
    )
    for profile, label, field in zip(
        profiles,
        ("final Excel workbook", "Excel template"),
        ("candidate_upload", "template_upload"),
    ):
        if profile[0] > MAX_CELLS_SCANNED:
            raise BasicValidationInputError(
                f"The {label} contains too many populated cells to process safely. "
                f"Each workbook must have no more than {MAX_CELLS_SCANNED:,} populated cells.",
                field,
            )
    return profiles


def _serialise_result(
    result,
    selected_checks: set[str],
    input_colours: list[str],
    candidate_filename: str,
    template_filename: str,
    candidate_sheet_names: tuple[str, ...],
    template_sheet_names: tuple[str, ...],
) -> BasicValidationResult:
    events: list[BasicValidationFinding] = []
    for event_type, source in (("error", result.errors), ("warning", result.warnings), ("not_run", result.not_run)):
        for event in source:
            actual_value = event.actual_value
            expected_value = event.expected_value
            description = event.description
            if (
                event.rule_code == "sheet_structure"
                and isinstance(actual_value, dict)
                and isinstance(expected_value, dict)
                and {"max_row", "max_column"}.issubset(actual_value)
                and {"max_row", "max_column"}.issubset(expected_value)
            ):
                description = _shape_change_description(actual_value, expected_value)
                actual_value = _shape_label(actual_value["max_row"], actual_value["max_column"])
                expected_value = _shape_label(expected_value["max_row"], expected_value["max_column"])
            events.append(BasicValidationFinding(
                type=event_type,
                rule_code=event.rule_code,
                rule_label=CHECK_LABELS.get(event.rule_code, event.rule_code),
                sheet_name=event.sheet_name,
                cell_reference=event.cell_reference,
                description=description,
                actual_value=None if actual_value is None else str(actual_value),
                expected_value=None if expected_value is None else str(expected_value),
            )
            )

    candidate_sheet_set = set(candidate_sheet_names)
    template_sheet_set = set(template_sheet_names)
    unmatched_sheets = candidate_sheet_set != template_sheet_set
    if unmatched_sheets and "sheet_structure" in selected_checks:
        missing_sheets = [name for name in template_sheet_names if name not in candidate_sheet_set]
        unexpected_sheets = [name for name in candidate_sheet_names if name not in template_sheet_set]
        for sheet_name in missing_sheets:
            events.append(
                BasicValidationFinding(
                    type="error",
                    rule_code="sheet_structure",
                    rule_label=CHECK_LABELS["sheet_structure"],
                    sheet_name=sheet_name,
                    cell_reference=None,
                    description="Expected sheet was removed.",
                    actual_value="No sheet",
                    expected_value=f"Sheet {sheet_name}",
                )
            )
        for sheet_name in unexpected_sheets:
            events.append(
                BasicValidationFinding(
                    type="error",
                    rule_code="sheet_structure",
                    rule_label=CHECK_LABELS["sheet_structure"],
                    sheet_name=sheet_name,
                    cell_reference=None,
                    description="Unexpected sheet was added.",
                    actual_value=f"Sheet {sheet_name}",
                    expected_value="No sheet",
                )
            )

    if unmatched_sheets:
        unavailable_checks = {
            "formula_difference": (
                "We couldn't compare formulas because the workbook and template have different sheet names. "
                "Match the sheet names, then run the check again."
            ),
            "unexpected_formula": (
                "We couldn't check for unexpected formulas because the workbook and template have different "
                "sheet names. Match the sheet names, then run the check again."
            ),
        }
        reported_not_run = {event.rule_code for event in events if event.type == "not_run"}
        for rule_code, description in unavailable_checks.items():
            if rule_code in selected_checks and rule_code not in reported_not_run:
                events.append(
                    BasicValidationFinding(
                        type="not_run",
                        rule_code=rule_code,
                        rule_label=CHECK_LABELS[rule_code],
                        sheet_name=None,
                        cell_reference=None,
                        description=description,
                        actual_value=None,
                        expected_value=None,
                    )
                )

    outcomes: list[BasicCheckOutcome] = []
    for rule_code, label in CHECK_LABELS.items():
        if rule_code not in selected_checks:
            continue
        rule_events = [event for event in events if event.rule_code == rule_code]
        rule_errors = sum(event.type == "error" for event in rule_events)
        rule_warnings = sum(event.type == "warning" for event in rule_events)
        not_run = any(event.type == "not_run" for event in rule_events)
        outcomes.append(
            BasicCheckOutcome(
                rule_code=rule_code,
                label=label,
                status=(
                    "issues"
                    if rule_errors
                    else "not_run"
                    if not_run
                    else "warning"
                    if rule_warnings
                    else "passed"
                ),
                issue_count=rule_errors + rule_warnings,
                processed_count=result.processed_counts.get(rule_code, 0),
            )
        )

    unexpected_formula_already_not_run = any(
        event.rule_code == "unexpected_formula" and event.type == "not_run"
        for event in events
    )
    if "unexpected_formula" in selected_checks and not input_colours and not unexpected_formula_already_not_run:
        events.append(
            BasicValidationFinding(
                type="not_run",
                rule_code="unexpected_formula",
                rule_label=CHECK_LABELS["unexpected_formula"],
                sheet_name=None,
                cell_reference=None,
                description=(
                    "This check needs solid fill colours on blank cells in the template "
                    "to identify input cells. No supported fill colours were found."
                ),
                actual_value=None,
                expected_value=None,
            )
        )
        outcomes = [
            BasicCheckOutcome(
                rule_code=outcome.rule_code,
                label=outcome.label,
                status="not_run",
                issue_count=outcome.issue_count,
                processed_count=outcome.processed_count,
            )
            if outcome.rule_code == "unexpected_formula"
            else outcome
            for outcome in outcomes
        ]

    has_errors = any(event.type == "error" for event in events)
    has_not_run = any(event.type == "not_run" for event in events)
    return BasicValidationResult(
        status="failed" if has_errors else "incomplete" if has_not_run or not result.complete else "passed",
        candidate_filename=candidate_filename,
        template_filename=template_filename,
        selected_count=len(selected_checks),
        error_count=sum(event.type == "error" for event in events),
        warning_count=sum(event.type == "warning" for event in events),
        complete=result.complete and not has_not_run,
        outcomes=tuple(outcomes),
        events=tuple(events),
        fill_colour_count=len(input_colours),
    )


def validate_basic_workbooks(
    request: BasicValidationRequest,
    *,
    working_directory: str | Path | None = None,
    progress_callback: Callable[[BasicValidationStage], None] | None = None,
) -> BasicValidationResult:
    """Run selected DataPrepKit checks; upload bytes are deleted when this call returns."""
    selected, candidate_bytes, template_bytes = _validate_basic_request_inputs(request)
    candidate_profile = _inspect_workbook(candidate_bytes)
    template_profile = _inspect_workbook(
        template_bytes,
        collect_input_colours="unexpected_formula" in selected,
    )
    candidate_sheet_names = candidate_profile.sheet_names
    template_sheet_names = template_profile.sheet_names
    input_colours = list(template_profile.input_colours)
    profiles = _validate_workbook_profiles(candidate_profile, template_profile)
    use_in_memory_mode = all(
        cell_count <= MAX_IN_MEMORY_CELLS_PER_WORKBOOK
        for cell_count, _is_sparse in profiles
    )

    try:
        from dataprepkit.validation import load_validation_config, validate_excel
    except ImportError as exc:
        raise RuntimeError("The DataPrepKit validation package is not installed.") from exc

    if working_directory is None:
        temporary_context = tempfile.TemporaryDirectory(prefix="dvs-basic-validation-")
    else:
        temp_path = Path(working_directory)
        temp_path.mkdir(parents=True, exist_ok=True)
        temporary_context = nullcontext(temp_path)

    with temporary_context as temporary_directory:
        temp_path = Path(temporary_directory)
        if working_directory is None:
            (temp_path / OWNER_PID_FILENAME).write_text(str(os.getpid()), encoding="ascii")
        candidate_path = temp_path / "candidate.xlsx"
        template_path = temp_path / "template.xlsx"
        candidate_path.write_bytes(candidate_bytes)
        template_path.write_bytes(template_bytes)
        del candidate_bytes, template_bytes
        config = load_validation_config(
            _validation_config(
                selected,
                input_colours,
                read_only=not use_in_memory_mode,
            )
        )
        if progress_callback is not None:
            progress_callback(RUNNING_CHECKS)
        result = validate_excel(
            candidate_path=candidate_path,
            reference_path=template_path,
            config=config,
            run_id=None,
        )
        return _serialise_result(
            result,
            selected,
            input_colours,
            Path(request.candidate_filename or "final workbook.xlsx").name,
            Path(request.template_filename or "template.xlsx").name,
            candidate_sheet_names,
            template_sheet_names,
        )


def validate_basic_request(request: BasicValidationRequest) -> None:
    """Check request fields and package safety before accepting a background job.

    The populated-cell scan runs inside the isolated worker, where progress can be
    reported and where the worker enforces the same budget before DataPrepKit loads
    either workbook.
    """
    _validate_basic_request_inputs(request, scan_all_xml=False)


def _validate_basic_request_inputs(
    request: BasicValidationRequest,
    *,
    scan_all_xml: bool = True,
) -> tuple[set[str], bytes, bytes]:
    if not isinstance(request, BasicValidationRequest):
        raise BasicValidationInputError("The validation request could not be read. Try uploading the files again.")
    selected: set[str] = set()
    errors: list[BasicValidationFieldError] = []
    if (
        not isinstance(request.selected_checks, (list, tuple))
        or any(not isinstance(check, str) for check in request.selected_checks)
    ):
        errors.append(
            BasicValidationFieldError(
                "checks",
                "The selected validation checks are not recognised. Reload the page and try again.",
            )
        )
    else:
        selected = set(request.selected_checks)
    if not errors and selected - set(CHECK_LABELS):
        errors.append(
            BasicValidationFieldError(
                "checks",
                "The selected validation checks are not recognised. Reload the page and try again.",
            )
        )
    elif not errors and not selected:
        errors.append(BasicValidationFieldError("checks", "Select at least one validation check."))

    candidate = None
    try:
        candidate = _decode_upload(
            request.candidate_contents,
            request.candidate_filename,
            "final Excel workbook",
            "candidate_upload",
        )
    except BasicValidationInputError as exc:
        errors.extend(exc.errors)
    if candidate is not None:
        try:
            _validate_xlsx_container(
                candidate,
                "final Excel workbook",
                "candidate_upload",
                scan_all_xml=scan_all_xml,
            )
        except BasicValidationInputError as exc:
            errors.extend(exc.errors)

    template = None
    try:
        template = _decode_upload(
            request.template_contents,
            request.template_filename,
            "Excel template",
            "template_upload",
        )
    except BasicValidationInputError as exc:
        errors.extend(exc.errors)
    if template is not None:
        try:
            _validate_xlsx_container(
                template,
                "Excel template",
                "template_upload",
                scan_all_xml=scan_all_xml,
            )
        except BasicValidationInputError as exc:
            errors.extend(exc.errors)

    if candidate is not None and template is not None and len(candidate) + len(template) > MAX_WORKBOOK_BYTES:
        errors.append(
            BasicValidationFieldError(
                "candidate_upload",
                "The two workbooks must be 100 MB or smaller in total.",
            )
        )

    if errors:
        field_order = {"candidate_upload": 0, "template_upload": 1, "checks": 2}
        errors.sort(key=lambda error: field_order.get(error.field, len(field_order)))
        raise BasicValidationInputError(errors=tuple(errors))
    assert candidate is not None and template is not None
    return selected, candidate, template
