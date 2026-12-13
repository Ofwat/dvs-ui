"""OpenDocument Spreadsheet exports for completed validation results."""

from __future__ import annotations

from dataclasses import asdict
from io import BytesIO
from pathlib import PurePosixPath, PureWindowsPath
import re
from typing import Iterable, Iterator
from xml.sax.saxutils import XMLGenerator
from xml.sax.xmlreader import AttributesImpl
from zipfile import ZIP_STORED, ZIP_DEFLATED, ZipFile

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
_ODS_MIME_TYPE = "application/vnd.oasis.opendocument.spreadsheet"
_OFFICE_NS = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_STYLE_NS = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
_TABLE_NS = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_FO_NS = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"


def build_results_ods(result: BasicValidationResult) -> bytes:
    """Create an ODS report with a summary tab and one tab per validation check."""
    output = BytesIO()
    with ZipFile(output, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", _ODS_MIME_TYPE, compress_type=ZIP_STORED)
        with archive.open("content.xml", mode="w") as content:
            _write_content_xml(content, result)
        for name, document in _support_documents().items():
            archive.writestr(name, document, compress_type=ZIP_DEFLATED)
        archive.writestr("META-INF/manifest.xml", _manifest_xml(), compress_type=ZIP_DEFLATED)
    return output.getvalue()


def _write_content_xml(output, result: BasicValidationResult) -> None:
    xml = XMLGenerator(output, encoding="utf-8", short_empty_elements=True)
    xml.startDocument()
    xml.startElement(
        "office:document-content",
        AttributesImpl(
            {
                "xmlns:office": _OFFICE_NS,
                "xmlns:style": _STYLE_NS,
                "xmlns:table": _TABLE_NS,
                "xmlns:text": _TEXT_NS,
                "xmlns:fo": _FO_NS,
                "office:version": "1.2",
            }
        ),
    )
    xml.startElement("office:automatic-styles", AttributesImpl({}))
    xml.startElement(
        "style:style",
        AttributesImpl({"style:name": "bold-cell", "style:family": "table-cell"}),
    )
    xml.startElement("style:text-properties", AttributesImpl({"fo:font-weight": "bold"}))
    xml.endElement("style:text-properties")
    xml.endElement("style:style")
    xml.endElement("office:automatic-styles")
    xml.startElement("office:body", AttributesImpl({}))
    xml.startElement("office:spreadsheet", AttributesImpl({}))
    filter_ranges = []
    for sheet_index, (title, rows) in enumerate(_report_sheets(result), start=1):
        xml.startElement("table:table", AttributesImpl({"table:name": title}))
        header_row = 8 if title == "Summary" else 5
        filter_end_row = header_row
        header_width = 0
        in_findings = True
        for row_index, row in enumerate(rows):
            row_number = row_index + 1
            if row_number == header_row:
                header_width = len(row)
            elif title == "Summary" and row_number > header_row:
                filter_end_row = row_number
            elif title != "Summary" and row_number > header_row and in_findings:
                if len(row) == header_width:
                    filter_end_row = row_number
                else:
                    in_findings = False
            xml.startElement("table:table-row", AttributesImpl({}))
            for value in row:
                _write_cell(xml, value, bold=row_index == 0)
            xml.endElement("table:table-row")
        xml.endElement("table:table")
        if header_width:
            filter_ranges.append((sheet_index, title, header_row, filter_end_row, header_width))
    if filter_ranges:
        xml.startElement("table:database-ranges", AttributesImpl({}))
        for sheet_index, title, header_row, end_row, width in filter_ranges:
            target = (
                f"'{title}'.$A${header_row}:"
                f"${_column_name(width)}${max(header_row, end_row)}"
            )
            xml.startElement(
                "table:database-range",
                AttributesImpl(
                    {
                        "table:name": f"Validation_Filter_{sheet_index}",
                        "table:orientation": "column",
                        "table:target-range-address": target,
                        "table:display-filter-buttons": "true",
                        "table:contains-header": "true",
                    }
                ),
            )
            xml.endElement("table:database-range")
        xml.endElement("table:database-ranges")
    xml.endElement("office:spreadsheet")
    xml.endElement("office:body")
    xml.endElement("office:document-content")
    xml.endDocument()


def _column_name(column_number: int) -> str:
    """Convert a one-based spreadsheet column number to its A1 label."""
    name = ""
    while column_number:
        column_number, remainder = divmod(column_number - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _report_sheets(result: BasicValidationResult) -> Iterator[tuple[str, Iterator[list]]]:
    def summary_rows():
        yield ["Validation results", ""]
        yield ["Final workbook", result.candidate_filename]
        yield ["Template", result.template_filename]
        yield ["Overall status", result.status.replace("_", " ").capitalize()]
        yield ["Issues found", result.error_count]
        yield ["Warnings", result.warning_count]
        yield []
        yield ["Check", "Status", "Issues"]
        for outcome in result.outcomes:
            yield [
                outcome.label,
                _STATUS_LABELS.get(outcome.status, "Not run"),
                outcome.issue_count,
            ]

    yield "Summary", summary_rows()

    for outcome in result.outcomes:
        title = _SHEET_TITLES.get(outcome.rule_code, outcome.label[:31])[:31]
        yield title, _detail_rows(result, outcome)


def _detail_rows(result: BasicValidationResult, outcome) -> Iterator[list]:
    yield ["Check", outcome.label]
    yield ["Status", _STATUS_LABELS.get(outcome.status, "Not run")]
    yield ["Issues", outcome.issue_count]
    yield []
    yield rule_finding_headers(outcome.rule_code)

    has_findings = False
    for row in iter_rule_finding_rows(
        outcome.rule_code,
        _finding_dicts_for_sheet(result.events, outcome.rule_code),
    ):
        has_findings = True
        yield row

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
        yield []
        yield ["Why this check was not run"]
        yield [first_not_run.description or "This check could not be run."]
        for event in other_not_run:
            yield [event.description or "This check could not be run."]
    elif not has_findings:
        yield [f"No issues were found for {result.candidate_filename}."]


def _write_cell(xml: XMLGenerator, value, *, bold: bool = False) -> None:
    attributes = {"table:style-name": "bold-cell"} if bold else {}
    if value is None:
        xml.startElement("table:table-cell", AttributesImpl(attributes))
        xml.endElement("table:table-cell")
        return

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        text = str(value)
        attributes.update({"office:value-type": "float", "office:value": text})
    else:
        text = str(value)
        attributes["office:value-type"] = "string"

    xml.startElement("table:table-cell", AttributesImpl(attributes))
    xml.startElement("text:p", AttributesImpl({}))
    xml.characters(_xml_safe_text(text))
    xml.endElement("text:p")
    xml.endElement("table:table-cell")


def _xml_safe_text(value: str) -> str:
    return "".join(
        character
        for character in value
        if character in "\t\n\r"
        or " " <= character <= "\ud7ff"
        or "\ue000" <= character <= "\ufffd"
        or "\U00010000" <= character <= "\U0010ffff"
    )


def _manifest_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.2">'
        f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{_ODS_MIME_TYPE}" '
        'manifest:version="1.2"/>'
        '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
        '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
        '<manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>'
        '<manifest:file-entry manifest:full-path="settings.xml" manifest:media-type="text/xml"/>'
        '</manifest:manifest>'
    )


def _support_documents() -> dict[str, str]:
    return {
        "styles.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<office:document-styles xmlns:office="{_OFFICE_NS}" xmlns:style="{_STYLE_NS}" '
            f'xmlns:fo="{_FO_NS}" office:version="1.2">'
            '<office:font-face-decls/><office:styles/><office:automatic-styles/><office:master-styles/>'
            '</office:document-styles>'
        ),
        "meta.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<office:document-meta xmlns:office="{_OFFICE_NS}" '
            'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" office:version="1.2">'
            '<office:meta><meta:generator>Validation Service</meta:generator></office:meta>'
            '</office:document-meta>'
        ),
        "settings.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<office:document-settings xmlns:office="{_OFFICE_NS}" office:version="1.2">'
            '<office:settings/></office:document-settings>'
        ),
    }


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


def build_results_filename(candidate_filename: str) -> str:
    """Return a safe ODS filename based on the uploaded workbook name."""
    basename = PureWindowsPath(candidate_filename).name
    basename = PurePosixPath(basename).name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", PureWindowsPath(basename).stem).strip(".-")
    return f"{stem or 'workbook'}-validation-results.ods"
