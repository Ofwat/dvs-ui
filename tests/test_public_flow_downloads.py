from __future__ import annotations

import unittest
import base64
from io import BytesIO

from openpyxl import load_workbook

from application.basic_validation_models import (
    BasicCheckOutcome,
    BasicValidationFinding,
    BasicValidationResult,
)
from public_flow.dash_adapter import build_public_results_download


class PublicFlowDownloadTests(unittest.TestCase):
    def test_results_download_serializes_typed_validation_result_as_excel(self):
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

        self.assertEqual(payload["filename"], "final-workbook-validation-results.xlsx")
        self.assertEqual(payload["type"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        workbook = load_workbook(BytesIO(base64.b64decode(payload["content"])), data_only=True)
        self.assertEqual(workbook.sheetnames, ["Summary", "Structure differences"])
        self.assertEqual(workbook["Summary"]["A9"].value, "Structure difference")
        self.assertEqual(workbook["Structure differences"]["A7"].value, "Data")
        self.assertEqual(workbook["Structure differences"]["D7"].value, "Expected sheet was removed")


if __name__ == "__main__":
    unittest.main()
