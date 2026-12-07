from __future__ import annotations

import unittest
from io import BytesIO
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

import example_dqchecks


class InMemoryWorkbookChecksTests(unittest.TestCase):
    def test_uploaded_workbook_bytes_are_opened_as_memory_streams(self):
        opened_workbooks = []

        class FakeWorkbook:
            def close(self):
                pass

        def fake_load_workbook(source, *, data_only):
            self.assertIsInstance(source, BytesIO)
            opened_workbooks.append((data_only, source.getvalue()))
            return FakeWorkbook()

        panacea = SimpleNamespace(
            find_formula_differences=lambda *_: None,
            find_formula_errors=lambda *_: None,
            find_missing_sheets=lambda *_: None,
            find_shape_differences=lambda *_: None,
            find_pk_errors=lambda *_: None,
        )
        with (
            patch.dict(sys.modules, {"dqchecks": SimpleNamespace(panacea=panacea)}),
            patch.object(example_dqchecks.openpyxl, "load_workbook", side_effect=fake_load_workbook),
        ):
            result = example_dqchecks.perform_checks(b"template-bytes", b"submission-bytes")

        self.assertTrue(result.empty)
        self.assertEqual(
            opened_workbooks,
            [
                (False, b"template-bytes"),
                (True, b"template-bytes"),
                (False, b"submission-bytes"),
                (True, b"submission-bytes"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
