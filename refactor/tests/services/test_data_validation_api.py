from io import BytesIO
import tempfile
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile
from pathlib import Path

from openpyxl import Workbook

from refactor.services.data_validation_api import (
    InvalidWorkbookError,
    validate_csv_rows,
    validate_workbooks,
)


class DataValidationApiTests(unittest.TestCase):
    def _write_csv(self, content: str) -> Path:
        tmp_dir = Path(tempfile.mkdtemp(prefix="data-validation-api-"))
        csv_path = tmp_dir / "input.csv"
        csv_path.write_text(content, encoding="utf-8")
        return csv_path

    def test_validate_csv_rows_returns_valid_result_when_required_fields_exist(self):
        path = self._write_csv("name,email\nAlice,alice@example.com\n")

        result = validate_csv_rows(path, ["name", "email"])

        self.assertTrue(result.valid)
        self.assertEqual(result.total_rows, 1)
        self.assertEqual(result.issue_count, 0)
        self.assertEqual(result.issues, [])

    def test_validate_csv_rows_reports_missing_column(self):
        path = self._write_csv("name\nAlice\n")

        result = validate_csv_rows(path, ["name", "email"])

        self.assertFalse(result.valid)
        self.assertEqual(result.issue_count, 1)
        issue = result.issues[0]
        self.assertEqual(issue.code, "missing_column")
        self.assertEqual(issue.field, "email")
        self.assertEqual(issue.row_number, 0)

    def test_validate_csv_rows_reports_missing_required_value(self):
        path = self._write_csv("name,email\nAlice,\n")

        result = validate_csv_rows(path, ["name", "email"])

        self.assertFalse(result.valid)
        self.assertEqual(result.issue_count, 1)
        issue = result.issues[0]
        self.assertEqual(issue.code, "missing_value")
        self.assertEqual(issue.field, "email")
        self.assertEqual(issue.row_number, 1)


class WorkbookValidationTests(unittest.TestCase):
    def _workbook(self, sheet_name: str) -> BytesIO:
        workbook = Workbook()
        workbook.active.title = sheet_name
        workbook.active.append(["Reference", "Value"])
        workbook.active.append(["A", 1])
        content = BytesIO()
        workbook.save(content)
        workbook.close()
        self.addCleanup(content.close)
        return content

    def test_matching_workbooks_have_no_issues(self):
        issues = validate_workbooks(self._workbook("Data"), self._workbook("Data"))

        self.assertTrue(issues.empty)

    def test_missing_worksheet_is_reported(self):
        issues = validate_workbooks(self._workbook("Expected data"), self._workbook("Other data"))

        self.assertFalse(issues.empty)
        self.assertIn("Expected data", issues.to_string())

    def test_reports_formula_and_reference_issues(self):
        def make_file(formula):
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "fOut_Data"
            sheet.append(["Report"])
            sheet.append(["Reference", "Value"])
            sheet.append([None, None])
            sheet.append(["A", formula])
            sheet.append([None, "#DIV/0!"])
            sheet.append(["A", 1])
            content = BytesIO()
            workbook.save(content)
            workbook.close()
            self.addCleanup(content.close)
            return content

        issues = validate_workbooks(make_file("=1"), make_file("=2"))

        self.assertEqual(set(issues["Error_Category"]), {
            "Formula Difference", "Formula Error", "Missing Reference", "Duplicate Reference",
        })

    def test_styled_tail_does_not_change_dimensions_or_add_reference_issues(self):
        def make_file(style_cell=None):
            workbook = Workbook()
            sheet = workbook.active
            sheet.title = "fOut_Data"
            sheet.append(["Report"])
            sheet.append(["Reference", "Value"])
            sheet.append([None, None])
            sheet.append(["A", 1])
            if style_cell:
                sheet[style_cell].number_format = "0.00"
            content = BytesIO()
            workbook.save(content)
            workbook.close()
            self.addCleanup(content.close)
            return content

        issues = validate_workbooks(make_file(), make_file("XFD100000"))

        self.assertTrue(issues.empty)

    def test_formula_and_its_saved_error_are_both_checked(self):
        template = self._workbook("Data")
        workbook = Workbook()
        workbook.active.title = "Data"
        workbook.active.append(["Reference", "Value"])
        workbook.active.append(["A", "=1/0"])
        source = BytesIO()
        workbook.save(source)
        workbook.close()

        final = BytesIO()
        namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        with source, ZipFile(source) as original, ZipFile(final, "w") as updated:
            for entry in original.infolist():
                content = original.read(entry)
                if entry.filename == "xl/worksheets/sheet1.xml":
                    worksheet = ElementTree.fromstring(content)
                    cell = worksheet.find(f".//{namespace}c[@r='B2']")
                    cell.set("t", "e")
                    cell.find(f"{namespace}v").text = "#DIV/0!"
                    content = ElementTree.tostring(worksheet)
                updated.writestr(entry, content)

        with final:
            issues = validate_workbooks(template, final)

        self.assertEqual(issues["Cell_Cd"].tolist(), ["B2", "B2"])
        self.assertEqual(issues["Error_Category"].tolist(), ["Formula Difference", "Formula Error"])

    def test_unreadable_final_workbook_is_reported(self):
        with BytesIO(b"not an XLSX file") as invalid:
            with self.assertRaisesRegex(InvalidWorkbookError, "final workbook could not be read"):
                validate_workbooks(self._workbook("Data"), invalid)


if __name__ == "__main__":
    unittest.main()

