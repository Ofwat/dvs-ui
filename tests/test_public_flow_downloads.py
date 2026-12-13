from __future__ import annotations

import unittest
import base64
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree

from application.basic_validation_models import (
    BasicCheckOutcome,
    BasicValidationFinding,
    BasicValidationResult,
)
from public_flow.dash_adapter import build_public_results_download


class PublicFlowDownloadTests(unittest.TestCase):
    def test_results_download_serializes_typed_validation_result_as_ods(self):
        result = BasicValidationResult(
            status="failed",
            candidate_filename="final workbook.xlsx",
            template_filename="template.xlsx",
            selected_count=1,
            error_count=1,
            warning_count=0,
            complete=True,
            outcomes=(BasicCheckOutcome("sheet_structure", "Structure difference", "issues", 1, 4),),
            events=(
                BasicValidationFinding(
                    "error", "sheet_structure", "Structure difference", "Data", None,
                    "Expected sheet was removed", None, "Data",
                ),
            ),
            fill_colour_count=0,
        )

        payload = build_public_results_download(result)

        self.assertEqual(payload["filename"], "final-workbook-validation-results.ods")
        self.assertEqual(payload["type"], "application/vnd.oasis.opendocument.spreadsheet")
        with ZipFile(BytesIO(base64.b64decode(payload["content"]))) as archive:
            self.assertEqual(archive.read("mimetype"), b"application/vnd.oasis.opendocument.spreadsheet")
            root = ElementTree.fromstring(archive.read("content.xml"))
        ns = {
            "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
            "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
        }
        sheets = root.findall(".//table:table", ns)
        self.assertEqual(
            [sheet.attrib[f"{{{ns['table']}}}name"] for sheet in sheets],
            ["Summary", "Structure differences"],
        )
        sheet_rows = sheets[1].findall("table:table-row", ns)
        values = [
            "".join(cell.find("text:p", ns).itertext()) if cell.find("text:p", ns) is not None else None
            for cell in sheet_rows[5].findall("table:table-cell", ns)
        ]
        self.assertEqual(values, ["Data", "Data", "No sheet", "Expected sheet was removed"])


if __name__ == "__main__":
    unittest.main()
