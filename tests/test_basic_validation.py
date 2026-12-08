from __future__ import annotations

import base64
import csv
from io import BytesIO
import unittest

from openpyxl import Workbook
from openpyxl.styles import PatternFill

from pages.basic_validation import (
    CHECK_OPTIONS,
    _results_csv,
    _results_filename,
)
from services.basic_validation import (
    BasicValidationInputError,
    BasicValidationRequest,
    _template_input_colours,
    _should_use_sparse_in_memory_mode,
    validate_basic_workbooks,
)


def _upload(workbook: Workbook) -> str:
    stream = BytesIO()
    workbook.save(stream)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return f"data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,{encoded}"


class BasicValidationTests(unittest.TestCase):
    def test_page_defaults_to_the_four_dataprepkit_checks(self):
        self.assertEqual(
            [option["value"] for option in CHECK_OPTIONS],
            ["formula_difference", "sheet_structure", "formula_error", "unexpected_formula"],
        )

    def test_results_csv_includes_checks_findings_and_safe_filename(self):
        result_csv = _results_csv(
            {
                "outcomes": [
                    {
                        "label": "Formula difference",
                        "status": "issues",
                        "issue_count": 1,
                        "processed_count": 1,
                    }
                ],
                "events": [
                    {
                        "type": "error",
                        "rule_code": "formula_difference",
                        "sheet_name": "Data",
                        "cell_reference": "A1",
                        "description": "Formula changed",
                        "actual_value": "=SUM(1,2)",
                        "expected_value": "=SUM(2,3)",
                    },
                    {
                        "type": "not_run",
                        "rule_code": "formula_error",
                        "sheet_name": None,
                        "cell_reference": None,
                        "description": "Cached formula result unavailable",
                        "actual_value": None,
                        "expected_value": None,
                    },
                ],
            }
        )
        rows = list(csv.reader(result_csv.splitlines()))

        self.assertEqual(rows[1][0:3], ["Check", "Formula difference", "Issues found"])
        self.assertEqual(rows[2][1:8], ["Formula difference", "Issue found", "", "", "Data", "A1", "Formula changed"])
        self.assertEqual(rows[2][8], "'=SUM(1,2)")
        self.assertEqual(rows[3][1:3], ["Formula error", "Not run"])
        self.assertEqual(
            _results_filename(r"C:\\uploads\\AFW_2025-26.xlsx"),
            "AFW_2025-26-validation-results.csv",
        )

    def test_missing_template_is_reported_against_template_field(self):
        with self.assertRaises(BasicValidationInputError) as error:
            validate_basic_workbooks(
                BasicValidationRequest(
                    candidate_contents=_upload(Workbook()),
                    candidate_filename="final.xlsx",
                    template_contents=None,
                    template_filename=None,
                    selected_checks=("formula_difference",),
                )
            )
        self.assertEqual(error.exception.field_id, "basic-validation-template-label")

    def test_formula_and_structure_rules_run_against_uploaded_workbooks(self):
        template = Workbook()
        template.active.title = "Data"
        template.active["A2"] = "Anchor"
        template.active["B1"] = "=SUM(1,2)"

        candidate = Workbook()
        candidate.active.title = "Data"
        candidate.active["A2"] = "Anchor"
        candidate.active["B1"] = "=SUM(2,3)"

        result = validate_basic_workbooks(
            BasicValidationRequest(
                candidate_contents=_upload(candidate),
                candidate_filename="final.xlsx",
                template_contents=_upload(template),
                template_filename="template.xlsx",
                selected_checks=("formula_difference", "sheet_structure"),
            )
        )

        outcomes = {outcome.rule_code: outcome for outcome in result.outcomes}
        self.assertEqual(outcomes["sheet_structure"].status, "passed")
        self.assertEqual(outcomes["formula_difference"].status, "issues")
        self.assertTrue(any(event.rule_code == "formula_difference" for event in result.events))
        self.assertEqual(result.candidate_filename, "final.xlsx")

    def test_unexpected_formula_uses_blank_filled_template_cells(self):
        template = Workbook()
        template.active.title = "Data"
        template.active["A1"].fill = PatternFill(fill_type="solid", fgColor="FFFFFF00")
        template.active["C3"] = "Anchor"

        candidate = Workbook()
        candidate.active.title = "Data"
        candidate.active["A1"].fill = PatternFill(fill_type="solid", fgColor="FFFFFF00")
        candidate.active["A1"] = "=1+1"
        candidate.active["C3"] = "Anchor"

        result = validate_basic_workbooks(
            BasicValidationRequest(
                candidate_contents=_upload(candidate),
                candidate_filename="final.xlsx",
                template_contents=_upload(template),
                template_filename="template.xlsx",
                selected_checks=("unexpected_formula",),
            )
        )

        self.assertEqual(result.outcomes[0].status, "issues")
        self.assertEqual(result.events[0].cell_reference, "A1")

    def test_template_colour_scan_ignores_empty_cells_in_inflated_dimensions(self):
        template = Workbook()
        template.active["A1"].fill = PatternFill(fill_type="solid", fgColor="FFFFFF00")
        template.active["XFD200"] = "Dimension anchor"

        contents = _upload(template)
        encoded = contents.partition(",")[2]
        template_bytes = base64.b64decode(encoded)

        self.assertEqual(_template_input_colours(template_bytes), ["#FFFF00"])
        self.assertTrue(_should_use_sparse_in_memory_mode(template_bytes, template_bytes))


if __name__ == "__main__":
    unittest.main()
