from __future__ import annotations

import unittest

from application.basic_validation_models import (
    BasicCheckOutcome,
    BasicValidationFinding,
    BasicValidationResult,
)
from public_flow.dash_adapter import build_public_results_download


class PublicFlowDownloadTests(unittest.TestCase):
    def test_results_download_serializes_typed_validation_result_as_csv(self):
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

        self.assertEqual(payload["filename"], "final-workbook-validation-results.csv")
        self.assertEqual(payload["type"], "text/csv")
        self.assertIn("Structure difference", payload["content"])
        self.assertIn("Expected sheet was removed", payload["content"])


if __name__ == "__main__":
    unittest.main()
