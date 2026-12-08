"""Application API for running the basic DataPrepKit workbook checks."""

from __future__ import annotations

import base64
import binascii
from dataclasses import asdict, dataclass
from io import BytesIO
import posixpath
import tempfile
from pathlib import Path
from typing import Any
from concurrent.futures import Future, ProcessPoolExecutor
from threading import Lock
from time import monotonic
from uuid import uuid4
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from openpyxl.utils.cell import range_boundaries


MAX_WORKBOOK_BYTES = 100 * 1024 * 1024
MAX_CELLS_SCANNED = 10_000_000
MAX_IN_MEMORY_CELLS_PER_WORKBOOK = 400_000
SPARSE_DIMENSION_MIN_AREA = 250_000
SPARSE_DIMENSION_RATIO = 10
_VALIDATION_POOL = ProcessPoolExecutor(max_workers=1)
_VALIDATION_JOBS: dict[str, tuple[Future | None, dict[str, Any] | None, float | None]] = {}
_VALIDATION_JOBS_LOCK = Lock()
_VALIDATION_RESULT_TTL_SECONDS = 600
EXCEL_ERROR_TOKENS = ["#DIV/0!", "#N/A", "#NAME?", "#REF!", "#VALUE!", "#NUM!", "#NULL!"]
_SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

CHECK_LABELS = {
    "formula_difference": "Formula difference",
    "sheet_structure": "Structure difference",
    "formula_error": "Formula error",
    "unexpected_formula": "Unexpected formula",
}


class BasicValidationInputError(ValueError):
    """A validation request that can be corrected by the user."""

    def __init__(self, message: str, field_id: str = "basic-validation-final-label"):
        super().__init__(message)
        self.field_id = field_id


@dataclass(frozen=True)
class BasicValidationRequest:
    candidate_contents: str | None
    candidate_filename: str | None
    template_contents: str | None
    template_filename: str | None
    selected_checks: tuple[str, ...]


@dataclass(frozen=True)
class BasicCheckOutcome:
    rule_code: str
    label: str
    status: str
    issue_count: int
    processed_count: int


@dataclass(frozen=True)
class BasicValidationFinding:
    type: str
    rule_code: str
    sheet_name: str | None
    cell_reference: str | None
    description: str
    actual_value: str | None
    expected_value: str | None


@dataclass(frozen=True)
class BasicValidationResult:
    status: str
    candidate_filename: str
    template_filename: str
    selected_count: int
    error_count: int
    warning_count: int
    complete: bool
    outcomes: tuple[BasicCheckOutcome, ...]
    events: tuple[BasicValidationFinding, ...]
    fill_colour_count: int

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe representation for the browser session store."""
        return asdict(self)


def _decode_upload(
    contents: str | None,
    filename: str | None,
    label: str,
    field_id: str,
) -> bytes:
    if not contents or not filename:
        raise BasicValidationInputError(f"Choose the {label}.", field_id)
    if not filename.casefold().endswith(".xlsx"):
        raise BasicValidationInputError(f"The {label} must be an Excel workbook (.xlsx).", field_id)
    header, separator, payload = contents.partition(",")
    if not separator or ";base64" not in header.casefold():
        raise BasicValidationInputError(f"The {label} could not be read. Choose it again.", field_id)
    if len(payload) > ((MAX_WORKBOOK_BYTES + 2) // 3) * 4:
        raise BasicValidationInputError("Each Excel workbook must be 100 MB or smaller.", field_id)
    try:
        workbook_bytes = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise BasicValidationInputError(f"The {label} could not be read. Choose it again.", field_id) from None
    if not workbook_bytes:
        raise BasicValidationInputError(f"The {label} is empty.", field_id)
    if len(workbook_bytes) > MAX_WORKBOOK_BYTES:
        raise BasicValidationInputError("Each Excel workbook must be 100 MB or smaller.", field_id)
    return workbook_bytes


def _template_input_colours(template_bytes: bytes) -> list[str]:
    """Infer input colours from stored blank, solid-RGB cells in an XLSX package.

    Stream the worksheet XML so sparse files with an inflated used-range dimension do not
    expand into millions of empty cells during this metadata scan.
    """
    colours: set[str] = set()
    main = f"{{{_SHEET_NS}}}"
    with ZipFile(BytesIO(template_bytes)) as package:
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

        style_colours: list[str | None] = []
        for style in cell_xfs_node if cell_xfs_node is not None else ():
            try:
                fill_id = int(style.get("fillId", "0"))
            except ValueError:
                style_colours.append(None)
                continue
            style_colours.append(fill_colours[fill_id] if fill_id < len(fill_colours) else None)

        workbook = ET.fromstring(package.read("xl/workbook.xml"))
        relationships = ET.fromstring(package.read("xl/_rels/workbook.xml.rels"))
        targets = {
            relationship.get("Id"): relationship.get("Target")
            for relationship in relationships.findall(f"{{{_PACKAGE_REL_NS}}}Relationship")
            if relationship.get("TargetMode") != "External"
        }
        sheets = workbook.find(f"{main}sheets")
        if sheets is None:
            raise ValueError("The template workbook has no worksheets.")
        for sheet in sheets:
            relationship_id = sheet.get(f"{{{_REL_NS}}}id")
            target = targets.get(relationship_id)
            if not target:
                continue
            worksheet_path = posixpath.normpath(
                target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
            )
            if not worksheet_path.startswith("xl/"):
                raise ValueError("The template contains an invalid worksheet reference.")
            with package.open(worksheet_path) as worksheet_xml:
                for _, cell in ET.iterparse(worksheet_xml, events=("end",)):
                    if cell.tag != f"{main}c":
                        continue
                    try:
                        style_id = int(cell.get("s", "0"))
                    except ValueError:
                        cell.clear()
                        continue
                    colour = style_colours[style_id] if style_id < len(style_colours) else None
                    if colour:
                        has_value = (
                            cell.find(f"{main}f") is not None
                            or cell.find(f"{main}is") is not None
                            or (
                                (value := cell.find(f"{main}v")) is not None
                                and value.text not in (None, "")
                            )
                        )
                        if not has_value:
                            colours.add(colour)
                    cell.clear()
    return sorted(colours)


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


def _workbook_scan_profile(workbook_bytes: bytes) -> tuple[int, bool]:
    """Return the largest stored-cell count and whether an inflated sparse range exists."""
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

        largest_cell_count = 0
        has_inflated_sparse_range = False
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
                        element.clear()

            min_column, min_row, max_column, max_row = range_boundaries(dimension_ref)
            dimension_area = (max_column - min_column + 1) * (max_row - min_row + 1)
            if (
                dimension_area >= SPARSE_DIMENSION_MIN_AREA
                and dimension_area >= max(1, stored_cell_count) * SPARSE_DIMENSION_RATIO
            ):
                has_inflated_sparse_range = True
            largest_cell_count = max(largest_cell_count, stored_cell_count)
        return largest_cell_count, has_inflated_sparse_range


def _should_use_sparse_in_memory_mode(candidate_bytes: bytes, template_bytes: bytes) -> bool:
    """Use openpyxl's sparse cell index for small workbooks with inflated dimensions."""
    profiles = (
        _workbook_scan_profile(candidate_bytes),
        _workbook_scan_profile(template_bytes),
    )
    return any(
        is_sparse and cell_count <= MAX_IN_MEMORY_CELLS_PER_WORKBOOK
        for cell_count, is_sparse in profiles
    )


def _serialise_result(
    result,
    selected_checks: set[str],
    input_colours: list[str],
    candidate_filename: str,
    template_filename: str,
) -> BasicValidationResult:
    events: list[BasicValidationFinding] = []
    for event_type, source in (("error", result.errors), ("warning", result.warnings), ("not_run", result.not_run)):
        for event in source:
            events.append(BasicValidationFinding(
                type=event_type,
                rule_code=event.rule_code,
                sheet_name=event.sheet_name,
                cell_reference=event.cell_reference,
                description=event.description,
                actual_value=None if event.actual_value is None else str(event.actual_value),
                expected_value=None if event.expected_value is None else str(event.expected_value),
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
        outcomes.append(BasicCheckOutcome(
            rule_code=rule_code,
            label=label,
            status="not_run" if not_run else "issues" if rule_errors else "warning" if rule_warnings else "passed",
            issue_count=rule_errors + rule_warnings,
            processed_count=result.processed_counts.get(rule_code, 0),
        )
        )

    if "unexpected_formula" in selected_checks and not input_colours:
        events.append(
            BasicValidationFinding(
                type="not_run",
                rule_code="unexpected_formula",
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

    has_errors = bool(result.errors)
    has_not_run = bool(result.not_run) or ("unexpected_formula" in selected_checks and not input_colours)
    return BasicValidationResult(
        status="failed" if has_errors else "incomplete" if has_not_run or not result.complete else "passed",
        candidate_filename=candidate_filename,
        template_filename=template_filename,
        selected_count=len(selected_checks),
        error_count=len(result.errors),
        warning_count=len(result.warnings),
        complete=result.complete and not has_not_run,
        outcomes=tuple(outcomes),
        events=tuple(events),
        fill_colour_count=len(input_colours),
    )


def validate_basic_workbooks(request: BasicValidationRequest) -> dict[str, Any]:
    """Run selected DataPrepKit checks; upload bytes are deleted when this call returns."""
    selected = set(request.selected_checks)
    unknown = selected - set(CHECK_LABELS)
    if unknown:
        raise BasicValidationInputError("The selected validation checks are not recognised. Reload the page and try again.", "basic-validation-check-selection")
    if not selected:
        raise BasicValidationInputError("Select at least one validation check.", "basic-validation-check-selection")

    candidate_bytes = _decode_upload(
        request.candidate_contents,
        request.candidate_filename,
        "final Excel workbook",
        "basic-validation-final-label",
    )
    template_bytes = _decode_upload(
        request.template_contents,
        request.template_filename,
        "Excel template",
        "basic-validation-template-label",
    )
    if len(candidate_bytes) + len(template_bytes) > MAX_WORKBOOK_BYTES:
        raise BasicValidationInputError(
            "The two workbooks must be 100 MB or smaller in total.",
            "basic-validation-final-label",
        )
    input_colours = _template_input_colours(template_bytes) if "unexpected_formula" in selected else []
    use_sparse_in_memory_mode = _should_use_sparse_in_memory_mode(
        candidate_bytes,
        template_bytes,
    )

    try:
        from dataprepkit.validation import load_validation_config, validate_excel
    except ImportError as exc:
        raise RuntimeError("The DataPrepKit validation package is not installed.") from exc

    with tempfile.TemporaryDirectory(prefix="dvs-basic-validation-") as temporary_directory:
        temp_path = Path(temporary_directory)
        candidate_path = temp_path / "candidate.xlsx"
        template_path = temp_path / "template.xlsx"
        candidate_path.write_bytes(candidate_bytes)
        template_path.write_bytes(template_bytes)
        del candidate_bytes, template_bytes
        config = load_validation_config(
            _validation_config(
                selected,
                input_colours,
                read_only=not use_sparse_in_memory_mode,
            )
        )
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
        )


def start_basic_validation(request: BasicValidationRequest) -> str:
    """Submit validation to an isolated worker process and return its opaque job ID."""
    job_id = uuid4().hex
    future = _VALIDATION_POOL.submit(_validate_basic_workbooks_for_job, request)
    with _VALIDATION_JOBS_LOCK:
        now = monotonic()
        expired = [
            key
            for key, (_, _, expires_at) in _VALIDATION_JOBS.items()
            if expires_at is not None and expires_at <= now
        ]
        for key in expired:
            del _VALIDATION_JOBS[key]
        _VALIDATION_JOBS[job_id] = (future, None, None)
    return job_id


def _validate_basic_workbooks_for_job(request: BasicValidationRequest) -> dict[str, Any]:
    """Convert the domain result to a JSON-safe payload in the worker process."""
    return validate_basic_workbooks(request).to_dict()


def get_basic_validation_job(job_id: str) -> tuple[bool, dict[str, Any] | None]:
    """Poll a job; consume its result once complete and discard the retained Future."""
    with _VALIDATION_JOBS_LOCK:
        job = _VALIDATION_JOBS.get(job_id)
        if job is None:
            return True, {
                "status": "service_error",
                "message": "We could not find this validation. Upload your workbooks and try again.",
            }
        future, cached_result, expires_at = job
        if cached_result is not None:
            if expires_at is not None and expires_at <= monotonic():
                del _VALIDATION_JOBS[job_id]
                return True, {
                    "status": "service_error",
                    "message": "This validation has expired. Upload your workbooks and try again.",
                }
            return True, cached_result
        assert future is not None
        if not future.done():
            return False, None
        try:
            result = future.result()
        except BasicValidationInputError as exc:
            result = {"status": "input_error", "message": str(exc), "field_id": exc.field_id}
        except Exception:
            result = {
                "status": "service_error",
                "message": "We could not complete validation. Try again. Your uploaded workbooks were removed.",
            }
        _VALIDATION_JOBS[job_id] = (None, result, monotonic() + _VALIDATION_RESULT_TTL_SECONDS)
        return True, result
