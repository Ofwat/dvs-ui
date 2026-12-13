from __future__ import annotations

import base64
from io import BytesIO
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from xml.etree import ElementTree

from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill

from pages.basic_validation import (
    CHECK_OPTIONS,
    build_basic_validation_content,
    build_basic_validation_detail,
    build_basic_validation_summary,
)
from components.validation_result_tables import build_not_run_section
from web.basic_validation import (
    _form_with_errors,
    _form_field_errors,
    _input_error_field_id,
    _result_view_for_fragment,
    _poll_failure_state,
    _restore_validation_display,
    _should_preserve_result_view,
    _client_job_id,
    _progress_children,
)
from application.basic_validation_reports import build_results_filename, build_results_ods
from application.basic_validation import _estimate_seconds_for_bytes, estimate_validation_seconds
from application.basic_validation_models import (
    BasicCheckOutcome,
    BasicValidationFinding,
    BasicValidationInputError,
    BasicValidationPoll,
    BasicValidationRequest,
    BasicValidationResult,
    RUNNING_CHECKS,
)
from services.basic_validation import (
    _template_input_colours,
    MAX_CELLS_SCANNED,
    MAX_IN_MEMORY_CELLS_PER_WORKBOOK,
    _validation_config,
    _should_use_in_memory_mode,
    _workbook_scan_profile,
    validate_basic_request,
    validate_basic_workbooks,
)


_ODS_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
}


def _read_ods(data: bytes):
    with ZipFile(BytesIO(data)) as archive:
        self_mime = archive.infolist()[0]
        if self_mime.filename != "mimetype" or self_mime.compress_type != ZIP_STORED:
            raise AssertionError("The ODS mimetype entry must be first and uncompressed.")
        if archive.getinfo("content.xml").compress_type != ZIP_DEFLATED:
            raise AssertionError("The ODS content should be compressed.")
        if archive.read("mimetype").decode("ascii") != "application/vnd.oasis.opendocument.spreadsheet":
            raise AssertionError("The export is not an OpenDocument Spreadsheet.")
        root = ElementTree.fromstring(archive.read("content.xml"))
    sheets = {}
    for sheet in root.findall(".//table:table", _ODS_NS):
        rows = []
        for row in sheet.findall("table:table-row", _ODS_NS):
            values = []
            for cell in row.findall("table:table-cell", _ODS_NS):
                paragraph = cell.find("text:p", _ODS_NS)
                values.append("".join(paragraph.itertext()) if paragraph is not None else None)
            rows.append(tuple(values))
        sheets[sheet.attrib[f"{{{_ODS_NS['table']}}}name"]] = rows
    return root, sheets


def _upload(workbook: Workbook) -> str:
    stream = BytesIO()
    workbook.save(stream)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return f"data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,{encoded}"


class BasicValidationTests(unittest.TestCase):
    def test_invalid_or_legacy_start_time_does_not_show_an_unbounded_timer(self):
        for start_time in (0, -1, True, "yesterday"):
            with self.subTest(start_time=start_time):
                content = _progress_children(RUNNING_CHECKS, {"started_at": start_time})
                self.assertEqual(content[2].children, "Time elapsed: 0 seconds.")

    def test_progress_estimate_is_size_based_bounded_and_never_controls_validation(self):
        small = BasicValidationRequest(
            candidate_contents="data:application/octet-stream;base64,AA==",
            candidate_filename="final.xlsx",
            template_contents="data:application/octet-stream;base64,AA==",
            template_filename="template.xlsx",
            selected_checks=("formula_difference",),
        )
        large = BasicValidationRequest(
            candidate_contents="data:application/octet-stream;base64," + base64.b64encode(b"x" * 1_000_000).decode(),
            candidate_filename="final.xlsx",
            template_contents=None,
            template_filename="template.xlsx",
            selected_checks=("formula_difference",),
        )
        self.assertEqual(estimate_validation_seconds(small), 46)
        self.assertEqual(estimate_validation_seconds(large), 105)
        self.assertEqual(_estimate_seconds_for_bytes(1_711_302), 148)
        self.assertEqual(_estimate_seconds_for_bytes(100_000_000), 6_045)
        self.assertEqual(_estimate_seconds_for_bytes(1_000_000_000), 7_200)

    def test_formula_error_detail_filters_many_cell_level_not_run_events_linearly(self):
        class CountingEvent(dict):
            equality_checks = 0

            def __eq__(self, other):
                type(self).equality_checks += 1
                return super().__eq__(other)

        finding_count = 200
        events = [
            CountingEvent(
                type="not_run",
                rule_code="formula_error",
                rule_label="Formula error",
                sheet_name="Data",
                cell_reference=f"A{index}",
                description="Cached formula result unavailable.",
                actual_value=None,
                expected_value=None,
            )
            for index in range(finding_count)
        ]
        result = {
            "status": "incomplete",
            "candidate_filename": "final.xlsx",
            "outcomes": [
                {
                    "rule_code": "formula_error",
                    "label": "Formula error",
                    "status": "not_run",
                    "issue_count": 0,
                    "processed_count": finding_count,
                }
            ],
            "events": events,
        }

        page = build_basic_validation_detail("formula_error", result)

        self.assertIn(f"has {finding_count} findings for this check", str(page))
        self.assertLess(CountingEvent.equality_checks, finding_count * 2)

    def test_completed_result_defaults_to_summary_and_opens_detail_only_by_fragment(self):
        result = BasicValidationResult(
            status="failed",
            candidate_filename="final.xlsx",
            template_filename="template.xlsx",
            selected_count=1,
            error_count=1,
            warning_count=0,
            complete=True,
            outcomes=(BasicCheckOutcome("formula_difference", "Formula difference", "issues", 1, 1),),
            events=(BasicValidationFinding(
                "error", "formula_difference", "Formula difference", "Data", "A1",
                "Formula changed", "=1+1", "=1+2",
            ),),
            fill_colour_count=0,
        ).to_dict()

        summary = _result_view_for_fragment(result, "#basic-validation-results")
        detail = _result_view_for_fragment(result, "#basic-validation-detail-formula_difference")

        self.assertIn("Results for final.xlsx", str(summary))
        self.assertNotIn("govuk-heading-xl", str(summary))
        self.assertIn("govuk-heading-xl", str(detail))
        self.assertIn("final.xlsx has 1 finding for this check.", str(detail))

    def test_terminal_workbook_input_error_uses_shared_feedback_component(self):
        page = _result_view_for_fragment(
            {"status": "input_error", "message": "The workbook exceeds the cell limit."},
            None,
        )

        self.assertIn("Workbook could not be processed", str(page))
        self.assertIn("exceeds the cell limit", str(page))

    def test_busy_validation_feedback_survives_results_rendering(self):
        page = _result_view_for_fragment(
            {
                "status": "busy",
                "message": "A validation is still running or stopping. Try again shortly.",
            },
            "#basic-validation-results",
        )

        self.assertIn("Validation could not be started", str(page))
        self.assertIn("Try again shortly", str(page))

    def test_pagination_anchor_keeps_the_current_check_detail_mounted(self):
        self.assertTrue(
            _should_preserve_result_view(
                {"url.hash": "url"},
                "#basic-validation-formula_difference-findings",
            )
        )
        self.assertFalse(
            _should_preserve_result_view(
                {"url.hash": "url"},
                "#basic-validation-detail-formula_difference",
            )
        )
        self.assertFalse(
            _should_preserve_result_view({"url.hash": "url"}, "#basic-validation-results")
        )

    def test_results_summary_contains_totals_and_links_but_not_finding_rows(self):
        result = BasicValidationResult(
            status="failed",
            candidate_filename="final.xlsx",
            template_filename="template.xlsx",
            selected_count=1,
            error_count=1,
            warning_count=0,
            complete=True,
            outcomes=(
                BasicCheckOutcome("formula_difference", "Formula difference", "issues", 1, 25),
            ),
            events=(
                BasicValidationFinding(
                    "error", "formula_difference", "Formula difference", "Data", "A1",
                    "Formula changed", "=SUM(A1:A2)", "=A1+A2",
                ),
            ),
            fill_colour_count=0,
        ).to_dict()

        summary = build_basic_validation_summary(result)
        markup = str(summary)

        self.assertIn("1 issue found", markup)
        self.assertIn("Check status", markup)
        self.assertNotIn("Items checked", markup)
        self.assertNotIn("Cells checked", markup)
        self.assertIn("#basic-validation-detail-formula_difference", markup)
        self.assertNotIn("=SUM(A1:A2)", markup)
        self.assertNotIn("Findings", markup)

    def test_finding_detail_uses_managed_columns_and_paginates_long_tables(self):
        findings = tuple(
            BasicValidationFinding(
                "error", "formula_difference", "Formula difference", "Data", f"A{index}",
                "Formula changed", "=SUM(A1:A2)", "=A1+A2",
            )
            for index in range(1, 26)
        )
        result = BasicValidationResult(
            status="failed",
            candidate_filename="final.xlsx",
            template_filename="template.xlsx",
            selected_count=1,
            error_count=len(findings),
            warning_count=0,
            complete=True,
            outcomes=(
                BasicCheckOutcome(
                    "formula_difference", "Formula difference", "issues", len(findings), 100
                ),
            ),
            events=findings,
            fill_colour_count=0,
        ).to_dict()

        detail = build_basic_validation_detail("formula_difference", result)
        markup = str(detail)

        self.assertIn("Expected", markup)
        self.assertIn("Found", markup)
        self.assertIn("Explanation", markup)
        self.assertIn("shared-paginated-table-navigation", markup)
        self.assertIn("basic-validation-formula_difference-findings", markup)

    def test_not_run_reason_names_the_affected_sheet(self):
        result = {
            "candidate_filename": "final.xlsx",
            "outcomes": [{
                "rule_code": "formula_difference", "label": "Formula difference",
                "status": "not_run", "issue_count": 0, "processed_count": 0,
            }],
            "events": [{
                "type": "not_run", "rule_code": "formula_difference",
                "sheet_name": "Quarterly_Data",
                "description": (
                    "We couldn't compare formulas because the workbook and template have different sheet names. "
                    "Match the sheet names, then run the check again."
                ),
            }],
        }

        detail = build_basic_validation_detail("formula_difference", result)

        self.assertIn(
            "Sheet Quarterly_Data: We couldn't compare formulas because the workbook and template have different "
            "sheet names. Match the sheet names, then run the check again.",
            str(detail),
        )
        self.assertIn("Why we could not compare formulas", str(detail))

    def test_partial_check_labels_skipped_comparisons_without_hiding_findings(self):
        result = {
            "candidate_filename": "final.xlsx",
            "outcomes": [{
                "rule_code": "formula_difference", "label": "Formula difference",
                "status": "issues", "issue_count": 1, "processed_count": 1,
            }],
            "events": [
                {
                    "type": "error", "rule_code": "formula_difference",
                    "sheet_name": "Data", "cell_reference": "A1",
                    "description": "Formula changed", "actual_value": "=A1", "expected_value": "=B1",
                },
                {
                    "type": "not_run", "rule_code": "formula_difference",
                    "sheet_name": "Other",
                    "description": (
                        "We couldn't compare formulas because the workbook and template have different sheet names. "
                        "Match the sheet names, then run the check again."
                    ),
                },
            ],
        }

        detail = build_basic_validation_detail("formula_difference", result)

        self.assertIn("Why some comparisons were skipped", str(detail))
        self.assertIn("Formula changed", str(detail))

    def test_shared_not_run_section_explains_skipped_checks_in_plain_language(self):
        section = build_not_run_section(
            "unexpected_formula",
            [{"description": "We couldn't check for unexpected formulas because the workbook and template have different sheet names."}],
            has_findings=False,
        )

        self.assertIn("Why we could not check for unexpected formulas", str(section))
        self.assertIn("different sheet names", str(section))

    def test_reentering_page_restores_running_validation_from_job_api(self):
        class PendingApi:
            def poll(self, owner_id, job_id):
                self.request = (owner_id, job_id)
                return BasicValidationPoll(complete=False)

        api = PendingApi()
        restored = _restore_validation_display(api, "browser:alice", {"job_id": "job-1"})

        self.assertEqual(api.request, ("browser:alice", "job-1"))
        self.assertEqual(restored[0:2], (False, None))
        self.assertEqual(restored[2][0].children, "Checking your workbooks")
        self.assertFalse(restored[3])
        self.assertIsNotNone(restored[4])
        self.assertIsNone(restored[5])
        self.assertTrue(restored[6])

    def test_reentering_page_restores_current_validation_stage(self):
        class PendingApi:
            def poll(self, owner_id, job_id):
                return BasicValidationPoll(complete=False, stage=RUNNING_CHECKS)

        restored = _restore_validation_display(PendingApi(), "browser:alice", {"job_id": "job-1"})

        self.assertEqual(restored[2][0].children, "Running your checks")

    def test_reentering_page_restores_completed_result_from_job_api(self):
        result = BasicValidationResult(
            status="passed", candidate_filename="final.xlsx", template_filename="template.xlsx",
            selected_count=1, error_count=0, warning_count=0, complete=True,
            outcomes=(), events=(), fill_colour_count=0,
        )

        class CompleteApi:
            def poll(self, owner_id, job_id):
                return BasicValidationPoll(complete=True, result=result)

        restored = _restore_validation_display(CompleteApi(), "browser:alice", {"job_id": "job-1"})

        self.assertEqual(restored[:4], (True, None, "", True))
        self.assertIsNone(restored[4])
        self.assertEqual(restored[5], result.to_dict())
        self.assertFalse(restored[6])

    def test_reentering_page_keeps_retrying_when_status_api_is_temporarily_unavailable(self):
        class UnavailableApi:
            def poll(self, owner_id, job_id):
                raise RuntimeError("temporary outage")

        restored = _restore_validation_display(
            UnavailableApi(), "browser:alice", {"job_id": "job-1"}
        )

        self.assertFalse(restored[0])
        self.assertIn("keep trying", restored[2])
        self.assertFalse(restored[3])
        self.assertIsNotNone(restored[4])
        self.assertIsNone(restored[5])
        self.assertTrue(restored[6])

    def test_repeated_poll_failures_are_bounded_and_keep_the_job_id(self):
        job = {"job_id": "job-1", "poll_failures": 0}

        for _ in range(3):
            job, label = _poll_failure_state(job)

        self.assertEqual(job["job_id"], "job-1")
        self.assertEqual(job["poll_failures"], 3)
        self.assertIn("cancel validation", label)
        self.assertEqual(_poll_failure_state({"job_id": "job-1", "poll_failures": 10})[0]["poll_failures"], 3)

    def test_client_reported_upload_type_error_is_not_rendered_twice(self):
        errors = (
            BasicValidationInputError(
                "The final Excel workbook must have a .xlsx extension.",
                "candidate_upload",
            ).errors[0],
            BasicValidationInputError(
                "Choose the Excel template.", "template_upload"
            ).errors[0],
            BasicValidationInputError(
                "Select at least one validation check.", "checks"
            ).errors[0],
        )

        rendered = _form_field_errors(errors, {"filename": "final.xlsm"}, None)

        self.assertNotIn("candidate_upload", rendered)
        self.assertEqual(rendered["template_upload"], "Choose the Excel template.")
        self.assertEqual(rendered["checks"], "Select at least one validation check.")

    def test_page_defaults_to_the_four_dataprepkit_checks(self):
        self.assertEqual(
            [option["value"] for option in CHECK_OPTIONS],
            ["formula_difference", "sheet_structure", "formula_error", "unexpected_formula"],
        )

    def test_dataprepkit_scan_limit_is_bounded_for_large_workbooks(self):
        config = _validation_config(
            {"formula_difference"}, [], read_only=True
        )

        self.assertEqual(config["runtime"]["max_cells_scanned"], MAX_CELLS_SCANNED)
        self.assertEqual(MAX_CELLS_SCANNED, 1_000_000)
        self.assertEqual(MAX_IN_MEMORY_CELLS_PER_WORKBOOK, 350_000)

    def test_workbooks_between_memory_threshold_and_scan_limit_are_allowed_read_only(self):
        with patch(
            "services.basic_validation._workbook_scan_profile",
            side_effect=[(MAX_CELLS_SCANNED, False), (1, False)],
        ):
            self.assertFalse(_should_use_in_memory_mode(b"candidate", b"template"))

    def test_large_candidate_or_template_is_rejected_before_check_engine_runs(self):
        with patch(
            "services.basic_validation._workbook_scan_profile",
            side_effect=[(MAX_CELLS_SCANNED + 1, False), (1, False)],
        ):
            with self.assertRaises(BasicValidationInputError) as candidate_error:
                _should_use_in_memory_mode(b"candidate", b"template")
        self.assertEqual(candidate_error.exception.field, "candidate_upload")

        with patch(
            "services.basic_validation._workbook_scan_profile",
            side_effect=[(1, False), (MAX_CELLS_SCANNED + 1, False)],
        ):
            with self.assertRaises(BasicValidationInputError) as template_error:
                _should_use_in_memory_mode(b"candidate", b"template")
        self.assertEqual(template_error.exception.field, "template_upload")

    def test_page_uses_shared_progress_region(self):
        def find_by_id(node, element_id):
            if getattr(node, "id", None) == element_id:
                return node
            children = getattr(node, "children", None)
            if isinstance(children, (list, tuple)):
                for child in children:
                    found = find_by_id(child, element_id)
                    if found is not None:
                        return found
            elif children is not None:
                return find_by_id(children, element_id)
            return None

        content = build_basic_validation_content()
        region = find_by_id(content, "basic-validation-progress-region")
        job = find_by_id(content, "basic-validation-job")
        cancel_action = find_by_id(content, "basic-validation-progress-cancel-action")

        self.assertIsNotNone(region)
        self.assertEqual(job.storage_type, "session")
        self.assertEqual(region.children[0].children[1].id, "basic-validation-progress-progress")
        self.assertEqual(region.children[1].id, "basic-validation-progress-tick")
        self.assertEqual(region.children[1].interval, 1000)
        self.assertEqual(cancel_action.children[0].id, "basic-validation-cancel")

    def test_results_ods_has_summary_and_check_tabs_without_checked_item_counters(self):
        result_bytes = build_results_ods(
            BasicValidationResult(
                status="failed",
                candidate_filename="final.xlsx",
                template_filename="template.xlsx",
                selected_count=2,
                error_count=1,
                warning_count=0,
                complete=True,
                outcomes=(
                    BasicCheckOutcome("formula_difference", "Formula difference", "issues", 1, 1),
                    BasicCheckOutcome("formula_error", "Formula error", "not_run", 1, 0),
                ),
                events=(
                    BasicValidationFinding(
                        "error", "formula_difference", "Formula difference", "Data", "A1",
                        "Formula changed", "=SUM(1,2)", "=SUM(2,3)",
                    ),
                    BasicValidationFinding(
                        "not_run", "formula_error", "Formula error", "Data", "A1",
                        "Cached formula result unavailable", None, None,
                    ),
                ),
                fill_colour_count=0,
            )
        )
        root, sheets = _read_ods(result_bytes)
        self.assertEqual(list(sheets), ["Summary", "Formula differences", "Formula errors"])
        filter_ranges = root.findall(".//table:database-range", _ODS_NS)
        self.assertEqual(len(filter_ranges), 3)
        filters_by_name = {
            item.attrib[f"{{{_ODS_NS['table']}}}target-range-address"]: item.attrib
            for item in filter_ranges
        }
        self.assertIn("'Summary'.$A$8:$C$10", filters_by_name)
        self.assertIn("'Formula differences'.$A$5:$E$6", filters_by_name)
        self.assertIn("'Formula errors'.$A$5:$D$6", filters_by_name)
        self.assertTrue(all(
            attributes[f"{{{_ODS_NS['table']}}}display-filter-buttons"] == "true"
            for attributes in filters_by_name.values()
        ))
        self.assertTrue(all(
            attributes[f"{{{_ODS_NS['table']}}}orientation"] == "column"
            for attributes in filters_by_name.values()
        ))
        summary_rows = sheets["Summary"]
        self.assertEqual(summary_rows[7], ("Check", "Status", "Issues"))
        self.assertEqual(summary_rows[8], ("Formula difference", "Issues found", "1"))
        formula_rows = sheets["Formula differences"]
        self.assertEqual(formula_rows[4], ("Sheet", "Cell", "Expected", "Found", "Explanation"))
        self.assertEqual(formula_rows[5], ("Data", "A1", "=SUM(2,3)", "=SUM(1,2)", "Formula changed."))
        formula_cell = root.find(
            ".//table:table[@table:name='Formula differences']/table:table-row[6]/table:table-cell[4]",
            _ODS_NS,
        )
        self.assertEqual(formula_cell.attrib[f"{{{_ODS_NS['office']}}}value-type"], "string")
        formula_error_rows = sheets["Formula errors"]
        self.assertEqual(formula_error_rows[4], ("Sheet", "Cell", "Error", "Explanation"))
        self.assertEqual(formula_error_rows[5], ("Data", "A1", "No cached value", "Recalculate the workbook to update the formula output."))
        exported_text = " ".join(str(cell) for rows in sheets.values() for row in rows for cell in row if cell)
        self.assertNotIn("Items checked", exported_text)
        self.assertNotIn("Cells checked", exported_text)
        self.assertEqual(
            build_results_filename(r"C:\\uploads\\AFW_2025-26.xlsx"),
            "AFW_2025-26-validation-results.ods",
        )

    def test_results_ods_exports_large_finding_sets_without_dropping_rows(self):
        finding_count = 5000
        result_bytes = build_results_ods(
            BasicValidationResult(
                status="failed",
                candidate_filename="final.xlsx",
                template_filename="template.xlsx",
                selected_count=1,
                error_count=finding_count,
                warning_count=0,
                complete=True,
                outcomes=(
                    BasicCheckOutcome(
                        "formula_difference", "Formula difference", "issues", finding_count, finding_count
                    ),
                ),
                events=tuple(
                    BasicValidationFinding(
                        "error", "formula_difference", "Formula difference", "Data", f"A{index}",
                        "Formula changed.", "=A1+1", "=A1",
                    )
                    for index in range(1, finding_count + 1)
                ),
                fill_colour_count=0,
            )
        )

        _, sheets = _read_ods(result_bytes)
        last_row = sheets["Formula differences"][-1]
        self.assertEqual(last_row, ("Data", f"A{finding_count}", "=A1", "=A1+1", "Formula changed."))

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
        self.assertEqual(error.exception.field, "template_upload")

    def test_wrong_upload_extensions_are_reported_against_the_matching_field(self):
        valid_workbook = _upload(Workbook())
        cases = [
            (
                BasicValidationRequest(
                    candidate_contents=valid_workbook,
                    candidate_filename="final.xlsm",
                    template_contents=valid_workbook,
                    template_filename="template.xlsx",
                    selected_checks=("formula_difference",),
                ),
                "candidate_upload",
                "The final Excel workbook must have a .xlsx extension.",
            ),
            (
                BasicValidationRequest(
                    candidate_contents=valid_workbook,
                    candidate_filename="final.xlsx",
                    template_contents=valid_workbook,
                    template_filename="template.xls",
                    selected_checks=("formula_difference",),
                ),
                "template_upload",
                "The Excel template must have a .xlsx extension.",
            ),
        ]
        for request, field, message in cases:
            with self.subTest(field=field):
                with self.assertRaises(BasicValidationInputError) as error:
                    validate_basic_workbooks(request)
                self.assertEqual(error.exception.field, field)
                self.assertEqual(str(error.exception), message)

    def test_request_validation_reports_all_check_and_upload_errors_together(self):
        request = BasicValidationRequest(
            candidate_contents=None,
            candidate_filename="final.xlsm",
            template_contents=None,
            template_filename=None,
            selected_checks=(),
        )
        with self.assertRaises(BasicValidationInputError) as error:
            validate_basic_request(request)

        self.assertEqual(
            [(item.field, item.message) for item in error.exception.errors],
            [
                ("candidate_upload", "The final Excel workbook must have a .xlsx extension."),
                ("template_upload", "Choose the Excel template."),
                ("checks", "Select at least one validation check."),
            ],
        )

    def test_request_validation_handles_malformed_client_types_without_crashing(self):
        request = BasicValidationRequest(
            candidate_contents=[],
            candidate_filename=[],
            template_contents=None,
            template_filename="template.xlsx",
            selected_checks=[{}],
        )
        with self.assertRaises(BasicValidationInputError) as error:
            validate_basic_request(request)
        self.assertEqual(
            {item.field for item in error.exception.errors},
            {"candidate_upload", "template_upload", "checks"},
        )

    def test_untrusted_job_store_accepts_only_bounded_string_ids(self):
        self.assertEqual(_client_job_id({"job_id": "job-1"}), "job-1")
        for job in (None, [], {"job_id": []}, {"job_id": ""}, {"job_id": "x" * 256}):
            with self.subTest(job_type=type(job).__name__):
                self.assertIsNone(_client_job_id(job))

    def test_request_validation_rejects_packages_that_expand_past_the_safety_limit(self):
        workbook_upload = _upload(Workbook())
        request = BasicValidationRequest(
            candidate_contents=workbook_upload,
            candidate_filename="candidate.xlsx",
            template_contents=workbook_upload,
            template_filename="template.xlsx",
            selected_checks=("formula_difference",),
        )
        with patch("services.basic_validation.MAX_UNCOMPRESSED_BYTES", 1):
            with self.assertRaises(BasicValidationInputError) as error:
                validate_basic_request(request)

        self.assertEqual([item.field for item in error.exception.errors], ["candidate_upload", "template_upload"])
        self.assertTrue(all("too large to process safely" in item.message for item in error.exception.errors))

    def test_worker_rejects_xml_entity_declarations_before_workbook_parser(self):
        valid_upload = _upload(Workbook())
        original_bytes = base64.b64decode(valid_upload.partition(",")[2])
        source = BytesIO(original_bytes)
        with ZipFile(source) as package:
            entries = [(name, package.read(name)) for name in package.namelist()]

        malicious_package = BytesIO()
        with ZipFile(malicious_package, "w") as package:
            for name, contents in entries:
                if name == "xl/worksheets/sheet1.xml":
                    contents = (
                        b'<!DOCTYPE worksheet [<!ENTITY expand "x">]>' + contents
                    )
                package.writestr(name, contents)
        malicious_upload = (
            "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,"
            + base64.b64encode(malicious_package.getvalue()).decode("ascii")
        )
        request = BasicValidationRequest(
            candidate_contents=malicious_upload,
            candidate_filename="candidate.xlsx",
            template_contents=valid_upload,
            template_filename="template.xlsx",
            selected_checks=("formula_difference",),
        )

        validate_basic_request(request)
        with self.assertRaises(BasicValidationInputError) as error:
            validate_basic_workbooks(request)

        self.assertIn("XML declarations", str(error.exception))

    def test_checkboxes_are_available_but_not_preselected(self):
        def find_by_id(node, element_id):
            if getattr(node, "id", None) == element_id:
                return node
            children = getattr(node, "children", None)
            if isinstance(children, (list, tuple)):
                for child in children:
                    found = find_by_id(child, element_id)
                    if found is not None:
                        return found
            elif children is not None:
                return find_by_id(children, element_id)
            return None

        content = build_basic_validation_content()
        checklist = find_by_id(content, "basic-validation-check-selection")
        self.assertEqual(checklist.data, [])
        self.assertIsNone(find_by_id(content, "basic-validation-final-status"))
        self.assertIsNone(find_by_id(content, "basic-validation-template-status"))

    def test_validation_start_form_can_clear_stale_errors_and_keep_selected_checks(self):
        form = _form_with_errors({}, selected_checks=["formula_difference"])
        markup = str(form)

        self.assertIn("formula_difference", markup)
        self.assertNotIn("Select at least one validation check", markup)

    def test_error_summary_is_before_the_heading_and_targets_visible_input(self):
        from pages.basic_validation import build_basic_validation_form
        from components.validation_service import build_error_summary

        def find_by_id(node, element_id):
            if getattr(node, "id", None) == element_id:
                return node
            children = getattr(node, "children", None)
            if isinstance(children, (list, tuple)):
                for child in children:
                    found = find_by_id(child, element_id)
                    if found is not None:
                        return found
            elif children is not None:
                return find_by_id(children, element_id)
            return None

        def find_link(node):
            if getattr(node, "href", None):
                return node
            children = getattr(node, "children", None)
            if isinstance(children, (list, tuple)):
                for child in children:
                    found = find_link(child)
                    if found is not None:
                        return found
            elif children is not None:
                return find_link(children)
            return None

        summary = build_error_summary(
            "There is a problem",
            [{"message": "Choose the final Excel workbook.", "field_id": _input_error_field_id("candidate_upload")}],
        )
        content = build_basic_validation_content()
        column = content.children
        self.assertEqual(content.className, "govuk-grid-row")
        self.assertEqual(column.className, "govuk-grid-column-full")
        self.assertEqual(column.children[0].id, "basic-validation-error-summary")
        self.assertEqual(column.children[-1].id, "basic-validation-results")
        upload_form = build_basic_validation_form(errors={"candidate_upload": "Choose the final Excel workbook."})
        self.assertEqual(find_link(summary).href, "#basic-validation-final-label-input")
        self.assertIsNotNone(find_by_id(upload_form, "basic-validation-final-label-error"))
        extension_error = "The final Excel workbook must have a .xlsx extension."
        mismatch_form = build_basic_validation_form(errors={"candidate_upload": extension_error})
        self.assertIn(
            extension_error,
            str(find_by_id(mismatch_form, "basic-validation-final-label-error")),
        )
        all_errors = {
            "candidate_upload": extension_error,
            "template_upload": "The Excel template must have a .xlsx extension.",
            "checks": "Select at least one validation check.",
        }
        multiple_error_form = build_basic_validation_form(errors=all_errors)
        self.assertIn(extension_error, str(find_by_id(multiple_error_form, "basic-validation-final-label-error")))
        self.assertIn(
            all_errors["template_upload"],
            str(find_by_id(multiple_error_form, "basic-validation-template-label-error")),
        )
        self.assertIn(
            all_errors["checks"],
            str(find_by_id(multiple_error_form, "basic-validation-check-selection-error")),
        )

    def test_formula_and_structure_rules_run_against_uploaded_workbooks(self):
        template = Workbook()
        template.active.title = "Data"
        template.active["A2"] = "Anchor"
        template.active["B1"] = "=SUM(1,2)"

        candidate = Workbook()
        candidate.active.title = "Data"
        candidate.active["A2"] = "Anchor"
        candidate.active["B1"] = "=SUM(2,3)"

        progress_stages = []
        result = validate_basic_workbooks(
            BasicValidationRequest(
                candidate_contents=_upload(candidate),
                candidate_filename="final.xlsx",
                template_contents=_upload(template),
                template_filename="template.xlsx",
                selected_checks=("formula_difference", "sheet_structure"),
            ),
            progress_callback=progress_stages.append,
        )

        outcomes = {outcome.rule_code: outcome for outcome in result.outcomes}
        self.assertEqual(outcomes["sheet_structure"].status, "passed")
        self.assertEqual(outcomes["formula_difference"].status, "issues")
        self.assertTrue(any(event.rule_code == "formula_difference" for event in result.events))
        self.assertEqual(result.candidate_filename, "final.xlsx")
        self.assertEqual(progress_stages, [RUNNING_CHECKS])

    def test_mismatched_workbook_tabs_fail_structure_and_do_not_pass_uncomparable_checks(self):
        template = Workbook()
        template.active.title = "Data"
        template.active["A1"] = "Expected template tab"

        candidate = Workbook()
        candidate.active.title = "Guidance"
        candidate.active["A1"] = "Instructions"
        candidate.active["B1"] = "=1+1"
        for name in ("Quarterly_Data", "Code Transformations", "Flat File"):
            candidate.create_sheet(name)

        result = validate_basic_workbooks(
            BasicValidationRequest(
                candidate_contents=_upload(candidate),
                candidate_filename="SWB.xlsx",
                template_contents=_upload(template),
                template_filename="dummy-template.xlsx",
                selected_checks=(
                    "formula_difference",
                    "sheet_structure",
                    "formula_error",
                    "unexpected_formula",
                ),
            )
        )

        outcomes = {outcome.rule_code: outcome for outcome in result.outcomes}
        self.assertEqual(result.status, "failed")
        self.assertEqual(outcomes["sheet_structure"].status, "issues")
        self.assertEqual(outcomes["formula_difference"].status, "not_run")
        self.assertEqual(outcomes["unexpected_formula"].status, "not_run")
        self.assertIn(outcomes["formula_error"].status, {"passed", "not_run"})
        structure_events = [
            event for event in result.events
            if event.rule_code == "sheet_structure" and event.type == "error"
        ]
        self.assertEqual(len(structure_events), 5)
        missing_event = next(event for event in structure_events if event.sheet_name == "Data")
        self.assertEqual(missing_event.expected_value, "Sheet Data")
        self.assertEqual(missing_event.actual_value, "No sheet")
        unexpected_event = next(
            event for event in structure_events if event.sheet_name == "Quarterly_Data"
        )
        self.assertEqual(unexpected_event.actual_value, "Sheet Quarterly_Data")
        self.assertEqual(unexpected_event.expected_value, "No sheet")
        self.assertTrue(any(
            event.rule_code == "formula_difference"
            and event.type == "not_run"
            and "different sheet names" in event.description
            and "run the check again" in event.description
            for event in result.events
        ))

    def test_structure_findings_summarise_expected_and_found_sheet_dimensions(self):
        template = Workbook()
        template.active.title = "G1"
        template.active["A1"] = "start"
        template.active["F5"] = "end"

        candidate = Workbook()
        candidate.active.title = "G1"
        candidate.active["A1"] = "start"
        candidate.active["A7"] = "end"

        result = validate_basic_workbooks(
            BasicValidationRequest(
                candidate_contents=_upload(candidate),
                candidate_filename="final.xlsx",
                template_contents=_upload(template),
                template_filename="template.xlsx",
                selected_checks=("sheet_structure",),
            )
        )

        event = next(item for item in result.events if item.rule_code == "sheet_structure")
        self.assertEqual(event.expected_value, "5 rows, 6 columns")
        self.assertEqual(event.actual_value, "7 rows, 1 column")
        self.assertEqual(event.description, "2 rows were added and 5 columns were removed.")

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
        self.assertTrue(_should_use_in_memory_mode(template_bytes, template_bytes))

    def test_small_workbooks_use_dataprepkit_in_memory_mode(self):
        workbook = Workbook()
        contents = base64.b64decode(_upload(workbook).partition(",")[2])

        self.assertTrue(_should_use_in_memory_mode(contents, contents))

    def test_cell_budget_counts_populated_cells_across_all_sheets(self):
        workbook = Workbook()
        workbook.active["A1"] = "first"
        second_sheet = workbook.create_sheet("Second")
        second_sheet["B2"] = "second"
        contents = base64.b64decode(_upload(workbook).partition(",")[2])

        self.assertEqual(_workbook_scan_profile(contents)[0], 2)

    def test_workbook_over_scan_limit_is_rejected_before_check_engine(self):
        with patch(
            "services.basic_validation._workbook_scan_profile",
            side_effect=[
                (MAX_CELLS_SCANNED + 1, False),
                (1, False),
            ],
        ):
            with self.assertRaises(BasicValidationInputError):
                _should_use_in_memory_mode(b"candidate", b"template")

    def test_request_preflight_leaves_populated_cell_scan_to_the_worker(self):
        workbook = Workbook()
        workbook.active["A1"] = "first"
        workbook.active["A2"] = "second"
        uploaded = _upload(workbook)
        request = BasicValidationRequest(
            uploaded,
            "candidate.xlsx",
            uploaded,
            "template.xlsx",
            ("formula_difference",),
        )

        with patch("services.basic_validation.MAX_CELLS_SCANNED", 1):
            validate_basic_request(request)

            with patch(
                "services.basic_validation._workbook_scan_profile",
                side_effect=[(2, False), (2, False)],
            ):
                with self.assertRaises(BasicValidationInputError) as error:
                    validate_basic_workbooks(request)

        self.assertEqual(error.exception.field, "candidate_upload")
        self.assertIn("no more than 1 populated cells", str(error.exception))


if __name__ == "__main__":
    unittest.main()
