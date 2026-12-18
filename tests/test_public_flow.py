from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Barrier
import unittest

from openpyxl import load_workbook

from application.basic_validation import BasicValidationApplication
from application.basic_validation_models import (
    BasicValidationBusyError,
    DEFAULT_BASIC_CHECKS,
    BasicValidationJobError,
    BasicValidationPoll,
    BasicValidationRequest,
    BasicValidationResult,
    RUNNING_CHECKS,
)
from public_flow import (
    FlowContext,
    FlowState,
    InvalidTransition,
    ManagedPublicFlow,
    SampleSubmissionRepository,
    SampleTemplateRepository,
    Submission,
    TransitionEvent,
    transition,
)
from public_flow.demo_template import build_demo_template
from public_flow.views import _result_detail_page, build_public_flow_page
from public_flow.dash_adapter import _resolve_public_upload
from public_flow.navigation import back_path_for_context, is_back_navigation, path_for_context, screen_for_context
from services.basic_validation import validate_basic_workbooks


def _upload(contents: bytes) -> str:
    encoded = base64.b64encode(contents).decode("ascii")
    return f"data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,{encoded}"


def _table_headers(table_wrapper):
    table = table_wrapper.children
    header_row = table.children[1].children.children
    return [cell.children for cell in header_row]


def _table_rows(table_wrapper):
    table = table_wrapper.children
    return [
        [cell.children for cell in row.children]
        for row in table.children[2].children
    ]


class InlineValidationJobs:
    def __init__(self):
        self.owner_id = None
        self.result = None
        self.request = None
        self.fail_on_submit = False
        self.busy_on_submit = False
        self.busy_job_id = None
        self.busy_poll = BasicValidationPoll(complete=False)
        self.cancelled_job_ids = []

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str:
        if self.busy_on_submit:
            raise BasicValidationBusyError(
                "validation is still stopping",
                active_job_id=self.busy_job_id,
            )
        if self.fail_on_submit:
            raise RuntimeError("simulated validation service failure")
        self.owner_id = owner_id
        self.request = request
        self.result = validate_basic_workbooks(request)
        return "job-123"

    def find_operation(self, owner_id: str, operation_id: str) -> str | None:
        return None

    def replace(
        self,
        owner_id: str,
        request: BasicValidationRequest,
        operation_id: str | None = None,
    ) -> str:
        return self.submit(owner_id, request)

    def validate_request(self, request: BasicValidationRequest) -> None:
        return None

    def poll(self, owner_id: str, job_id: str):
        if self.busy_job_id == job_id:
            return self.busy_poll
        if owner_id != self.owner_id or job_id != "job-123":
            return BasicValidationPoll(
                complete=True,
                error=BasicValidationJobError("service_error", "Validation not found."),
            )
        return BasicValidationPoll(complete=True, result=self.result)

    def cancel(self, owner_id: str, job_id: str):
        if self.busy_job_id == job_id:
            self.cancelled_job_ids.append(job_id)
            self.busy_job_id = None
            return True
        if owner_id != self.owner_id or job_id != "job-123":
            return False
        self.cancelled_job_ids.append(job_id)
        return True


class PublicFlowTests(unittest.TestCase):
    def setUp(self):
        self.jobs = InlineValidationJobs()
        self.validation = BasicValidationApplication(self.jobs)
        self.flow = ManagedPublicFlow(
            SampleSubmissionRepository(),
            SampleTemplateRepository(),
            self.validation,
        )
        self.owner_id = "browser:alice"
        self.context = self.flow.start()

    def test_managed_findings_use_shared_pagination_above_page_size(self):
        events = [
            {
                "type": "error", "rule_code": "formula_difference", "rule_label": "Formula difference",
                "sheet_name": "Data", "cell_reference": f"A{index}",
                "description": "Formula changed", "actual_value": "=A1", "expected_value": "=B1",
            }
            for index in range(1, 23)
        ]
        page = _result_detail_page(
            "formula_difference",
            FlowContext(state=FlowState.NEEDS_CHANGES, workbook_filename="final.xlsx"),
            {
                "outcomes": [{
                    "rule_code": "formula_difference", "label": "Formula difference", "status": "issues",
                    "issue_count": len(events), "processed_count": 40,
                }],
                "events": events,
            },
        )
        markup = str(page)
        self.assertIn("managed-formula_difference-findings", markup)
        self.assertIn("shared-paginated-table-navigation", markup)
        self.assertIn("Page 2", markup)

    def test_managed_partial_check_labels_skipped_comparisons(self):
        page = _result_detail_page(
            "formula_difference",
            FlowContext(state=FlowState.NEEDS_CHANGES, workbook_filename="final.xlsx"),
            {
                "outcomes": [{
                    "rule_code": "formula_difference", "label": "Formula difference", "status": "issues",
                    "issue_count": 1, "processed_count": 1,
                }],
                "events": [
                    {
                        "type": "error", "rule_code": "formula_difference", "sheet_name": "Data",
                        "cell_reference": "A1", "description": "Formula changed",
                        "actual_value": "=A1", "expected_value": "=B1",
                    },
                    {
                        "type": "not_run", "rule_code": "formula_difference", "sheet_name": "Other",
                        "description": (
                            "We couldn't compare formulas because the workbook and template have different sheet names. "
                            "Match the sheet names, then run the check again."
                        ),
                    },
                ],
            },
        )

        self.assertIn("Why some comparisons were skipped", str(page))
        self.assertIn("Formula changed", str(page))

    def _to_upload(self):
        context = self.flow.find_submission(self.context, self.owner_id, " aaaa-bbbb-cccc-1234 ")
        self.assertEqual(context.state, FlowState.SUBMISSION_FOUND)
        self.assertEqual(context.submission.company_name, "Anglian Water")
        context = self.flow.continue_to_upload(context)
        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        return context

    def test_success_path_runs_all_four_rules_through_the_validation_api(self):
        template = build_demo_template()
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "completed.xlsx", _upload(template)
        )
        first_operation_id = context.validation_operation_id

        self.assertEqual(context.state, FlowState.VALIDATING)
        self.assertEqual(context.validation_job_id, "job-123")
        self.assertEqual(len(first_operation_id), 32)
        self.assertGreater(context.validation_started_at, 0)
        self.assertGreaterEqual(context.validation_estimated_seconds, 5)
        self.assertNotIn("contents", context.to_dict())
        self.assertEqual(self.jobs.owner_id, self.owner_id)
        self.assertEqual(self.jobs.request.selected_checks, DEFAULT_BASIC_CHECKS)

        context = self.flow.poll_validation(context, self.owner_id)

        self.assertEqual(context.state, FlowState.SUCCEEDED)
        self.assertNotEqual(context.validation_operation_id, first_operation_id)
        self.assertNotIn("validation_result", context.to_dict())
        result = self.flow.get_validation_result(self.owner_id, context.validation_job_id)
        self.assertEqual(
            [item.rule_code for item in result.outcomes],
            list(DEFAULT_BASIC_CHECKS),
        )
        self.assertTrue(all(item.status == "passed" for item in result.outcomes))
        self.assertIsNone(self.flow.get_validation_result("browser:bob", context.validation_job_id))

    def test_duplicate_managed_submit_clicks_share_one_validation_job(self):
        class IdempotentJobs:
            def __init__(self):
                self.by_operation = {}
                self.requests = []

            def validate_request(self, request):
                return None

            def find_operation(self, owner_id, operation_id):
                return self.by_operation.get((owner_id, operation_id))

            def replace(self, owner_id, request, operation_id=None):
                if operation_id is not None:
                    existing = self.find_operation(owner_id, operation_id)
                    if existing is not None:
                        return existing
                job_id = f"job-{len(self.requests) + 1}"
                self.requests.append((owner_id, request, operation_id, job_id))
                if operation_id is not None:
                    self.by_operation[(owner_id, operation_id)] = job_id
                return job_id

            def submit(self, owner_id, request):
                raise AssertionError("Managed flow should use the replace job API")

            def poll(self, owner_id, job_id):
                return BasicValidationPoll(complete=False)

            def cancel(self, owner_id, job_id):
                return True

        jobs = IdempotentJobs()
        flow = ManagedPublicFlow(
            SampleSubmissionRepository(),
            SampleTemplateRepository(),
            BasicValidationApplication(jobs),
        )
        context = flow.start()
        context = flow.find_submission(context, "browser:alice", "aaaa-bbbb-cccc-1234")
        context = flow.continue_to_upload(context)
        contents = _upload(build_demo_template())
        barrier = Barrier(2)

        def submit_duplicate():
            barrier.wait(timeout=2)
            return flow.submit_workbook(
                context, "browser:alice", "completed.xlsx", contents
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _index: submit_duplicate(), range(2)))

        self.assertEqual(len(jobs.requests), 1)
        self.assertEqual(
            {response.validation_job_id for response in responses},
            {jobs.requests[0][3]},
        )

    def test_workbook_with_an_unexpected_formula_shows_issues(self):
        candidate = load_workbook(BytesIO(build_demo_template()))
        candidate.active["A2"] = "=1+1"
        stream = BytesIO()
        candidate.save(stream)
        candidate.close()

        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "completed.xlsx", _upload(stream.getvalue())
        )
        context = self.flow.poll_validation(context, self.owner_id)

        self.assertEqual(context.state, FlowState.NEEDS_CHANGES)
        result = self.flow.get_validation_result(self.owner_id, context.validation_job_id)
        self.assertTrue(
            any(event.rule_code == "unexpected_formula" for event in result.events)
        )

        context = transition(context, TransitionEvent.UPLOAD_CORRECTED_WORKBOOK)

        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        self.assertEqual(context.validation_job_id, "")
        self.assertEqual(context.workbook_filename, "")

    def test_managed_flow_reports_structure_mismatch_against_dummy_template(self):
        candidate = load_workbook(BytesIO(build_demo_template()))
        candidate.active.title = "Guidance"
        candidate.create_sheet("Quarterly_Data")
        candidate.create_sheet("Code Transformations")
        candidate.create_sheet("Flat File")
        stream = BytesIO()
        candidate.save(stream)
        candidate.close()

        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "SWB.xlsx", _upload(stream.getvalue())
        )
        context = self.flow.poll_validation(context, self.owner_id)

        self.assertEqual(context.state, FlowState.NEEDS_CHANGES)
        result = self.flow.get_validation_result(self.owner_id, context.validation_job_id)
        outcomes = {outcome.rule_code: outcome for outcome in result.outcomes}
        self.assertEqual(result.status, "failed")
        self.assertEqual(outcomes["sheet_structure"].status, "issues")
        self.assertEqual(outcomes["formula_difference"].status, "not_run")
        self.assertEqual(outcomes["unexpected_formula"].status, "not_run")
        detail = build_public_flow_page("results/sheet_structure", context, result.to_dict())
        findings_table = detail.children[-1].children
        finding_rows = findings_table.children[2].children
        self.assertEqual(len(finding_rows), 5)
        self.assertEqual(
            [row.children[0].children for row in finding_rows],
            ["Data", "Guidance", "Quarterly_Data", "Code Transformations", "Flat File"],
        )
        self.assertEqual(
            _table_headers(detail.children[-1]),
            ["Sheet", "Expected", "Found", "Explanation"],
        )
        missing_sheet = next(
            row for row in _table_rows(detail.children[-1]) if row[0] == "Data"
        )
        self.assertEqual(
            missing_sheet,
            ["Data", "Sheet Data", "No sheet", "Expected sheet was removed."],
        )

    def test_starting_again_resets_a_completed_flow(self):
        completed = self.flow.find_submission(self.context, self.owner_id, "aaaa-bbbb-cccc-1234")
        completed = self.flow.continue_to_upload(completed)
        completed = self.flow.submit_workbook(
            completed, self.owner_id, "completed.xlsx", _upload(build_demo_template())
        )
        completed = self.flow.poll_validation(completed, self.owner_id)

        restarted = self.flow.start(completed)

        self.assertEqual(restarted.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertEqual(restarted.validation_job_id, "")

    def test_starting_a_new_journey_cancels_the_owner_active_validation(self):
        self.jobs.owner_id = self.owner_id
        running = FlowContext(
            state=FlowState.VALIDATING,
            submission_id="aaaa-bbbb-cccc-1234",
            submission=SampleSubmissionRepository.SAMPLE,
            workbook_filename="candidate.xlsx",
            validation_job_id="job-123",
        )

        restarted = self.flow.start(running, self.owner_id)

        self.assertEqual(restarted.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertEqual(self.jobs.cancelled_job_ids, ["job-123"])

    def test_start_does_not_discard_active_job_without_owner_scope(self):
        running = FlowContext(
            state=FlowState.VALIDATING,
            submission_id="aaaa-bbbb-cccc-1234",
            submission=SampleSubmissionRepository.SAMPLE,
            validation_job_id="job-123",
        )

        unchanged = self.flow.start(running)

        self.assertEqual(unchanged, running)
        self.assertEqual(self.jobs.cancelled_job_ids, [])

    def test_start_preserves_validation_when_cancellation_and_poll_are_unavailable(self):
        class UnavailableJobs(InlineValidationJobs):
            def poll(self, owner_id, job_id):
                raise RuntimeError("temporary queue outage")

            def cancel(self, owner_id, job_id):
                raise RuntimeError("temporary queue outage")

        unavailable = UnavailableJobs()
        flow = ManagedPublicFlow(
            SampleSubmissionRepository(),
            SampleTemplateRepository(),
            BasicValidationApplication(unavailable),
        )
        running = FlowContext(
            state=FlowState.VALIDATING,
            submission_id="aaaa-bbbb-cccc-1234",
            submission=SampleSubmissionRepository.SAMPLE,
            validation_job_id="job-123",
        )

        retained = flow.start(running, self.owner_id)

        self.assertEqual(retained.state, FlowState.VALIDATING)
        self.assertEqual(retained.validation_job_id, "job-123")
        self.assertIn("keep trying", retained.error)

    def test_poll_transport_failure_preserves_job_for_retry(self):
        class TemporarilyUnavailableJobs(InlineValidationJobs):
            unavailable = True

            def poll(self, owner_id, job_id):
                if self.unavailable:
                    raise RuntimeError("temporary queue outage")
                return BasicValidationPoll(
                    complete=True,
                    result=BasicValidationResult(
                        status="passed",
                        candidate_filename="candidate.xlsx",
                        template_filename="template.xlsx",
                        selected_count=1,
                        error_count=0,
                        warning_count=0,
                        complete=True,
                        outcomes=(),
                        events=(),
                        fill_colour_count=0,
                    ),
                )

        jobs = TemporarilyUnavailableJobs()
        flow = ManagedPublicFlow(
            SampleSubmissionRepository(),
            SampleTemplateRepository(),
            BasicValidationApplication(jobs),
        )
        running = FlowContext(
            state=FlowState.VALIDATING,
            submission_id="aaaa-bbbb-cccc-1234",
            submission=SampleSubmissionRepository.SAMPLE,
            validation_job_id="job-123",
        )

        after_outage = flow.poll_validation(running, self.owner_id)
        jobs.unavailable = False
        after_recovery = flow.poll_validation(after_outage, self.owner_id)

        self.assertEqual(after_outage.state, FlowState.VALIDATING)
        self.assertEqual(after_outage.validation_job_id, "job-123")
        self.assertIn("keep trying", after_outage.error)
        self.assertEqual(after_recovery.state, FlowState.SUCCEEDED)
        self.assertEqual(after_recovery.validation_job_id, "job-123")

    def test_managed_progress_stage_survives_flow_context_serialization(self):
        running = FlowContext(
            state=FlowState.VALIDATING,
            submission_id="aaaa-bbbb-cccc-1234",
            submission=SampleSubmissionRepository.SAMPLE,
            validation_job_id="job-123",
        )

        updated = ManagedPublicFlow._context_for_poll(
            running,
            BasicValidationPoll(complete=False, stage=RUNNING_CHECKS),
        )

        self.assertEqual(updated.validation_stage, RUNNING_CHECKS)
        self.assertEqual(FlowContext.from_dict(updated.to_dict()), updated)

    def test_start_now_resets_a_stale_upload_error_and_submission(self):
        stale_context = FlowContext(
            state=FlowState.UPLOAD_WORKBOOK,
            submission_id="aaaa-bbbb-cccc-1234",
            submission=SampleSubmissionRepository.SAMPLE,
            workbook_filename="candidate.xlsx",
            error="Select an Excel workbook (.xlsx) file.",
        )

        restarted = self.flow.start(stale_context)

        self.assertEqual(restarted.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertEqual(restarted.submission_id, "")
        self.assertIsNone(restarted.submission)
        self.assertEqual(restarted.workbook_filename, "")
        self.assertEqual(restarted.error, "")
        self.assertEqual(restarted.validation_job_id, "")

    def test_unknown_id_returns_to_entry_state_with_error(self):
        context = self.flow.find_submission(self.context, self.owner_id, "not-a-submission")
        self.assertEqual(context.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertIn("not valid", context.error)

    def test_closed_submission_stops_before_workbook_upload(self):
        context = self.flow.find_submission(self.context, self.owner_id, "dddd-eeee-ffff-2343")
        self.assertEqual(context.state, FlowState.SUBMISSION_CLOSED)
        self.assertEqual(context.submission.status, "closed")

    def test_closed_submission_reset_action_uses_shared_action_spacing(self):
        page = build_public_flow_page(
            "closed",
            FlowContext(
                state=FlowState.SUBMISSION_CLOSED,
                submission_id=SampleSubmissionRepository.CLOSED_SAMPLE.submission_id,
                submission=SampleSubmissionRepository.CLOSED_SAMPLE,
            ),
        )

        self.assertEqual(page.children[0].className, "govuk-back-link")
        action_group = page.children[3]
        self.assertEqual(action_group.className, "app-action-group")
        self.assertEqual(action_group.children[0].id, "reset-public-flow")
        self.assertEqual(action_group.children[0].children, "Enter another submission ID")
        self.assertEqual(action_group.children[0].children, "Enter another submission ID")

    def test_blank_id_is_rejected_without_leaving_entry_state(self):
        context = self.flow.find_submission(self.context, self.owner_id, "   ")
        self.assertEqual(context.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertEqual(context.error, "Enter your submission ID.")

    def test_malformed_or_oversized_submission_ids_are_rejected(self):
        for value in ([], 123, "x" * 256, "bad\nvalue"):
            with self.subTest(value_type=type(value).__name__):
                context = self.flow.find_submission(self.context, self.owner_id, value)
                self.assertEqual(context.state, FlowState.ENTER_SUBMISSION_ID)
                self.assertIn("not valid", context.error)

    def test_invalid_upload_returns_to_upload_state_with_error(self):
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "workbook.xlsm", "not an xlsx"
        )
        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        self.assertEqual(
            context.error,
            "The Excel workbook (.xlsx) must have a .xlsx extension.",
        )

    def test_malformed_or_oversized_client_filenames_are_rejected(self):
        for value in ([], "x" * 256, "bad\nname.xlsx"):
            with self.subTest(value_type=type(value).__name__):
                context = self.flow.submit_workbook(
                    self._to_upload(), self.owner_id, value, _upload(build_demo_template())
                )
                self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
                self.assertIn("valid Excel workbook", context.error)

    def test_corrupt_xlsx_is_rejected_and_can_be_reuploaded(self):
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "corrupt.xlsx", _upload(b"not an xlsx workbook")
        )
        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        self.assertIn("not a valid Excel workbook", context.error)
        self.assertEqual(context.validation_job_id, "")

    def test_service_error_can_retry_with_a_fresh_upload(self):
        self.jobs.fail_on_submit = True
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "first.xlsx", _upload(build_demo_template())
        )
        self.assertEqual(context.state, FlowState.SERVICE_ERROR)

        self.jobs.fail_on_submit = False
        context = self.flow.submit_workbook(
            context, self.owner_id, "retry.xlsx", _upload(build_demo_template())
        )
        self.assertEqual(context.state, FlowState.VALIDATING)
        self.assertEqual(context.workbook_filename, "retry.xlsx")

    def test_busy_validation_keeps_upload_and_can_retry_without_reuploading(self):
        self.jobs.busy_on_submit = True
        contents = _upload(build_demo_template())
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "already-uploaded.xlsx", contents
        )

        self.assertEqual(context.state, FlowState.VALIDATION_BUSY)
        self.assertEqual(context.workbook_filename, "already-uploaded.xlsx")
        self.assertEqual(context.validation_job_id, "")
        self.assertIn("select Check workbook again", context.error)
        self.assertTrue(context.validation_busy)

        self.jobs.busy_on_submit = False
        retried = self.flow.submit_workbook(
            context, self.owner_id, "already-uploaded.xlsx", contents
        )

        self.assertEqual(retried.state, FlowState.VALIDATING)
        self.assertEqual(retried.workbook_filename, "already-uploaded.xlsx")
        self.assertEqual(retried.validation_job_id, "job-123")
        self.assertFalse(retried.validation_busy)

    def test_busy_validation_attaches_tab_to_active_job_and_releases_upload_for_retry(self):
        self.jobs.busy_on_submit = True
        self.jobs.busy_job_id = "existing-job"
        contents = _upload(build_demo_template())
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "new-upload.xlsx", contents
        )

        self.assertEqual(context.state, FlowState.VALIDATION_BUSY)
        self.assertEqual(context.validation_job_id, "existing-job")
        self.assertEqual(path_for_context(context), "/public-flow/checking-workbook")
        self.assertTrue(context.validation_busy)

        still_running = self.flow.poll_validation(context, self.owner_id)
        self.assertEqual(still_running, context)

        self.jobs.busy_poll = BasicValidationPoll(
            complete=True,
            error=BasicValidationJobError("cancelled", "The prior validation was cancelled."),
        )
        retry_ready = self.flow.poll_validation(context, self.owner_id)
        self.assertEqual(retry_ready.state, FlowState.VALIDATION_BUSY)
        self.assertEqual(retry_ready.validation_job_id, "")
        self.assertIn("Select Check workbook", retry_ready.error)
        self.assertEqual(retry_ready.workbook_filename, "new-upload.xlsx")

        self.jobs.busy_on_submit = False
        retried = self.flow.submit_workbook(retry_ready, self.owner_id, "new-upload.xlsx", contents)
        self.assertEqual(retried.state, FlowState.VALIDATING)
        self.assertEqual(retried.validation_job_id, "job-123")

    def test_busy_active_job_must_be_cancelled_before_back_or_submit_transition(self):
        context = transition(
            transition(
                self._to_upload(),
                TransitionEvent.SUBMIT_WORKBOOK,
                filename="retry.xlsx",
            ),
            TransitionEvent.VALIDATION_BUSY,
            active_job_id="active-job",
        )
        with self.assertRaises(InvalidTransition):
            transition(context, TransitionEvent.GO_BACK)
        with self.assertRaises(InvalidTransition):
            transition(context, TransitionEvent.SUBMIT_WORKBOOK, filename="retry.xlsx")

    def test_busy_upload_payload_is_recovered_only_when_current_upload_is_empty(self):
        stored = {"contents": "data:workbook", "filename": "retry.xlsx"}

        self.assertEqual(_resolve_public_upload(None, None, stored), ("data:workbook", "retry.xlsx"))
        self.assertEqual(
            _resolve_public_upload("data:new", "new.xlsx", stored),
            ("data:new", "new.xlsx"),
        )
        self.assertEqual(_resolve_public_upload(None, None, None), (None, None))

    def test_cancel_validation_returns_to_upload_and_clears_job_and_filename(self):
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "completed.xlsx", _upload(build_demo_template())
        )

        context = self.flow.cancel_validation(context, self.owner_id)

        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        self.assertEqual(context.validation_job_id, "")
        self.assertEqual(context.workbook_filename, "")
        self.assertEqual(self.jobs.cancelled_job_ids, ["job-123"])

    def test_revoked_submission_access_resets_the_flow_and_discards_stale_context(self):
        context = FlowContext(
            state=FlowState.VALIDATING,
            submission_id=SampleSubmissionRepository.SAMPLE.submission_id,
            submission=SampleSubmissionRepository.SAMPLE,
            workbook_filename="candidate.xlsx",
            validation_job_id="active-job",
            admin_test=True,
        )

        recovered = transition(context, TransitionEvent.SUBMISSION_ACCESS_REVOKED)

        self.assertEqual(recovered.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertIsNone(recovered.submission)
        self.assertEqual(recovered.submission_id, "")
        self.assertEqual(recovered.workbook_filename, "")
        self.assertEqual(recovered.validation_job_id, "")
        self.assertIn("submission is no longer available", recovered.error)
        self.assertEqual(FlowContext.from_dict(recovered.to_dict()), recovered)

    def test_uppercase_xlsx_extension_is_accepted(self):
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "completed.XLSX", _upload(build_demo_template())
        )
        self.assertEqual(context.state, FlowState.VALIDATING)

    def test_context_round_trips_through_session_safe_json_data(self):
        context = self.flow.find_submission(self.context, self.owner_id, "aaaa-bbbb-cccc-1234")
        restored = FlowContext.from_dict(context.to_dict())
        self.assertEqual(restored, context)

        validating = FlowContext(
            state=FlowState.VALIDATING,
            submission_id="aaaa-bbbb-cccc-1234",
            submission=SampleSubmissionRepository.SAMPLE,
            workbook_filename="final.xlsx",
            validation_job_id="opaque-job-id",
            validation_started_at=1_800_000_000,
            validation_estimated_seconds=7_200,
        )
        self.assertEqual(FlowContext.from_dict(validating.to_dict()), validating)
        self.assertNotIn("contents", validating.to_dict())

        busy = transition(
            validating,
            TransitionEvent.VALIDATION_BUSY,
            active_job_id="attached-job-id",
        )
        self.assertEqual(FlowContext.from_dict(busy.to_dict()), busy)
        self.assertTrue(busy.validation_busy)

        legacy_busy = FlowContext.from_dict({
            **context.to_dict(),
            "state": FlowState.UPLOAD_WORKBOOK.value,
            "workbook_filename": "retry.xlsx",
            "validation_busy": True,
        })
        self.assertEqual(legacy_busy.state, FlowState.VALIDATION_BUSY)

    def test_malformed_or_stale_browser_context_resets_instead_of_breaking_deep_links(self):
        base_submission = {
            "submission_id": "id",
            "process_name": "Process",
            "period": "2026",
            "company_name": "Company",
            "template_filename": "template.xlsx",
            "status": "open",
            "company_id": "company-id",
        }
        malformed_contexts = (
            "unexpected text",
            {"state": "unknown-state"},
            {"state": "submission_found", "submission": []},
            {"state": "submission_found", "submission": {"unexpected": "field"}},
            {"state": "submission_found", "submission_id": "id"},
            {"state": "upload_workbook"},
            {"state": "validating", "validation_job_id": "job"},
            {
                "state": "validating",
                "submission_id": "id",
                "submission": {**base_submission, "submission_id": "id"},
                "validation_job_id": "",
            },
            {
                "state": "succeeded",
                "submission_id": "id",
                "submission": {**base_submission, "submission_id": "id"},
            },
            {
                "state": "submission_found",
                "submission_id": "id",
                "submission": {**base_submission, "submission_id": "id", "company_name": "x" * 256},
            },
            {"state": "looking_up_submission"},
            {"state": "start", "submission_id": "bad\nidentifier"},
            {"state": "start", "workbook_filename": "bad\ud800name.xlsx"},
            {"state": "start", "validation_job_id": "bad\x00job"},
            {"state": "validating", "validation_job_id": 123},
            {"state": "validating", "validation_started_at": True},
            {"state": "upload_workbook", "validation_operation_id": "bad-operation"},
            {"state": "validating", "validation_estimated_seconds": 1_000_000},
            {"state": "validating", "admin_test": "false"},
            {"state": "submission_found", "submission": {**base_submission, "selected_checks": ["x"] * 33}},
            {"state": "submission_found", "submission": {**base_submission, "selected_checks": ["x" * 101]}},
        )
        for raw_context in malformed_contexts:
            with self.subTest(raw_context=type(raw_context).__name__):
                self.assertEqual(FlowContext.from_dict(raw_context), FlowContext())

    def test_browser_history_resolves_managed_screen_from_session_state(self):
        validating = FlowContext(
            state=FlowState.VALIDATING,
            validation_job_id="opaque-job-id",
        )
        completed = FlowContext(
            state=FlowState.SUCCEEDED,
            validation_job_id="opaque-job-id",
        )

        self.assertEqual(path_for_context(validating), "/public-flow/checking-workbook")
        self.assertEqual(screen_for_context(validating), "checking-workbook")
        self.assertEqual(path_for_context(completed), "/public-flow/success")
        self.assertEqual(screen_for_context(completed), "success")
        self.assertEqual(screen_for_context(completed, "/public-flow/start"), "success")
        self.assertEqual(
            screen_for_context(completed, "/public-flow/results/formula_difference"),
            "results/formula_difference",
        )

    def test_back_navigation_is_available_for_safe_managed_flow_steps(self):
        submission = SampleSubmissionRepository.SAMPLE
        submission_found = FlowContext(
            state=FlowState.SUBMISSION_FOUND,
            submission_id=submission.submission_id,
            submission=submission,
        )
        upload = FlowContext(state=FlowState.UPLOAD_WORKBOOK, submission_id=submission.submission_id, submission=submission)
        validating = FlowContext(state=FlowState.VALIDATING, submission_id=submission.submission_id, submission=submission)

        self.assertEqual(back_path_for_context(FlowContext(state=FlowState.ENTER_SUBMISSION_ID)), "/")
        self.assertEqual(back_path_for_context(submission_found), "/public-flow/submission-id")
        self.assertEqual(back_path_for_context(upload), "/public-flow/submission-found")
        self.assertEqual(back_path_for_context(validating), "/public-flow/upload-workbook")
        self.assertTrue(is_back_navigation(upload, "/public-flow/submission-found"))
        self.assertFalse(is_back_navigation(upload, "/public-flow/success"))
        self.assertTrue(is_back_navigation(submission_found, "/public-flow/start"))
        self.assertTrue(is_back_navigation(validating, "/public-flow/upload-workbook"))

    def test_back_from_validation_cancels_owner_scoped_job_and_returns_to_upload(self):
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "completed.xlsx", _upload(build_demo_template())
        )

        returned = self.flow.go_back(context, self.owner_id)

        self.assertEqual(returned.state, FlowState.UPLOAD_WORKBOOK)
        self.assertEqual(self.jobs.owner_id, self.owner_id)
        self.assertEqual(self.jobs.cancelled_job_ids, ["job-123"])
        self.assertEqual(returned.validation_job_id, "")
        self.assertEqual(returned.workbook_filename, "")

    def test_back_transition_preserves_submission_id_and_clears_upload_error(self):
        submission = SampleSubmissionRepository.SAMPLE
        found = FlowContext(
            state=FlowState.SUBMISSION_FOUND,
            submission_id=submission.submission_id,
            submission=submission,
        )
        upload = transition(found, TransitionEvent.CONTINUE_TO_UPLOAD)
        with_error = FlowContext(
            state=FlowState.SERVICE_ERROR,
            submission_id=upload.submission_id,
            submission=upload.submission,
            workbook_filename="final.xlsx",
            validation_job_id="stale-job",
            error="Try again.",
        )

        back_to_id = transition(found, TransitionEvent.GO_BACK)
        back_to_found = transition(with_error, TransitionEvent.GO_BACK)

        self.assertEqual(back_to_id.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertEqual(back_to_id.submission_id, submission.submission_id)
        self.assertIsNone(back_to_id.submission)
        self.assertEqual(back_to_found.state, FlowState.SUBMISSION_FOUND)
        self.assertEqual(back_to_found.submission, submission)
        self.assertEqual(back_to_found.workbook_filename, "")
        self.assertEqual(back_to_found.validation_job_id, "")
        self.assertEqual(back_to_found.error, "")

    def test_submission_found_template_download_uses_a_shared_govuk_download_button(self):
        context = FlowContext(
            state=FlowState.SUBMISSION_FOUND,
            submission=Submission(
                submission_id="aaaa-bbbb-cccc-1234",
                process_name="Quarterly Data",
                period="2026 to 2027, Quarter 2",
                company_name="Anglian Water",
                template_filename="AFW_QD_template.xlsx",
            ),
        )

        page = build_public_flow_page("submission-found", context)
        self.assertEqual(page.children[0].className, "govuk-back-link")
        action_group = page.children[3]
        template_link = action_group.children[0]

        self.assertEqual(template_link.to_plotly_json()["type"], "A")
        self.assertEqual(template_link.className, "govuk-button govuk-button--secondary")
        self.assertEqual(template_link.role, "button")
        self.assertEqual(template_link.download, "AFW_QD_template.xlsx")
        self.assertEqual(
            template_link.href,
            "/submission-files/aaaa-bbbb-cccc-1234/template",
        )
        self.assertEqual(action_group.children[1].children, "Continue to upload")
        self.assertEqual(action_group.className, "govuk-button-group")

    def test_checking_workbook_has_back_link_to_upload(self):
        context = FlowContext(
            state=FlowState.VALIDATING,
            submission=SampleSubmissionRepository.SAMPLE,
            validation_job_id="job-123",
            validation_started_at=1_800_000_000,
            validation_estimated_seconds=60,
        )

        page = build_public_flow_page("checking-workbook", context)

        self.assertEqual(page.children[0].className, "govuk-back-link")
        self.assertEqual(page.children[0].href, "/public-flow/upload-workbook")
        self.assertIn("valid workbooks and can be compared", str(page))
        self.assertIn("several minutes for large files", str(page))
        self.assertIn("Estimated time: about", str(page))

    def test_checking_workbook_shows_retry_guidance_without_dropping_progress(self):
        context = FlowContext(
            state=FlowState.VALIDATING,
            submission=SampleSubmissionRepository.SAMPLE,
            validation_job_id="job-123",
            error="We are having trouble checking validation progress. We will keep trying.",
        )

        page = build_public_flow_page("checking-workbook", context)

        self.assertIn("We are having trouble checking progress", str(page))
        self.assertIn("public-validation-progress-region", str(page))

    def test_results_page_has_back_link_to_upload(self):
        context = FlowContext(
            state=FlowState.NEEDS_CHANGES,
            submission=SampleSubmissionRepository.SAMPLE,
            workbook_filename="final.xlsx",
            validation_job_id="job-123",
        )
        result = {
            "status": "failed",
            "error_count": 1,
            "warning_count": 0,
            "outcomes": [],
            "events": [],
        }

        page = build_public_flow_page("needs-changes", context, result)

        self.assertEqual(page.children[0].className, "govuk-back-link")
        self.assertEqual(page.children[0].href, "/public-flow/upload-workbook")

    def test_upload_page_provides_an_updateable_error_summary_for_file_type_feedback(self):
        page = build_public_flow_page(
            "upload-workbook",
            FlowContext(
                state=FlowState.UPLOAD_WORKBOOK,
                submission_id=SampleSubmissionRepository.SAMPLE.submission_id,
                submission=SampleSubmissionRepository.SAMPLE,
            ),
        )
        error_summary = page.children[2]

        self.assertEqual(error_summary.id, "public-workbook-error-summary")
        self.assertTrue(error_summary.hidden)

        error_page = build_public_flow_page(
            "upload-workbook",
            FlowContext(
                state=FlowState.UPLOAD_WORKBOOK,
                submission_id=SampleSubmissionRepository.SAMPLE.submission_id,
                submission=SampleSubmissionRepository.SAMPLE,
                error="The Excel workbook (.xlsx) must have a .xlsx extension.",
            ),
        )

        self.assertFalse(error_page.children[2].hidden)
        self.assertIn(
            "The Excel workbook (.xlsx) must have a .xlsx extension.",
            str(error_page.children[2].children),
        )

    def test_success_results_follow_example_flow_with_check_status(self):
        context = FlowContext(state=FlowState.SUCCEEDED, workbook_filename="final.xlsx")
        result = {
            "status": "passed",
            "error_count": 0,
            "warning_count": 0,
            "outcomes": [
                {
                    "rule_code": "formula_difference",
                    "label": "Formula difference",
                    "status": "passed",
                    "issue_count": 0,
                    "processed_count": 12,
                }
            ],
            "events": [],
        }

        page = build_public_flow_page("success", context, result)
        markup = str(page)

        self.assertIn("Validation results", markup)
        self.assertNotIn("Validation complete", markup)
        self.assertIn("govuk-notification-banner--success", markup)
        self.assertIn("final.xlsx passed all four validation checks", markup)
        self.assertIn("Check status", markup)
        self.assertNotIn("Items checked", markup)
        self.assertNotIn("Cells checked", markup)
        self.assertIn("Formula difference", markup)
        self.assertNotIn("File checked", markup)
        self.assertNotIn("Results for final.xlsx", markup)

    def test_failure_results_follow_example_flow_with_issue_types_and_check_status(self):
        context = FlowContext(state=FlowState.NEEDS_CHANGES, workbook_filename="final.xlsx")
        result = {
            "status": "failed",
            "error_count": 1,
            "warning_count": 0,
            "outcomes": [
                {
                    "rule_code": "unexpected_formula",
                    "label": "Unexpected formula",
                    "status": "issues",
                    "issue_count": 1,
                    "processed_count": 12,
                },
                {
                    "rule_code": "formula_error",
                    "label": "Formula error",
                    "status": "not_run",
                    "issue_count": 0,
                    "processed_count": 0,
                },
            ],
            "events": [
                {
                    "type": "error",
                    "rule_code": "unexpected_formula",
                    "rule_label": "Unexpected formula",
                    "sheet_name": "Data",
                    "cell_reference": "A2",
                    "description": "Formula found in configured input cell",
                },
                {
                    "type": "not_run",
                    "rule_code": "formula_error",
                    "rule_label": "Formula error",
                    "sheet_name": "Quarterly_Data",
                    "description": "No cached formula result is available.",
                }
            ],
        }

        page = build_public_flow_page("needs-changes", context, result)
        markup = str(page)

        self.assertIn("Your workbook needs changes", markup)
        self.assertIn("Check status", markup)
        self.assertIn("Unexpected formula", markup)
        self.assertIn("/public-flow/results/unexpected_formula", markup)
        self.assertIn("final.xlsx needs changes", markup)
        self.assertIn("/public-flow/results/formula_error", markup)
        self.assertNotIn("Issue types", markup)
        self.assertNotIn("Formula found in configured input cell", markup)
        self.assertNotIn("File checked", markup)
        self.assertIn("Upload a corrected workbook", markup)
        self.assertIn("govuk-button--secondary", markup)

        detail_page = build_public_flow_page("results/unexpected_formula", context, result)

        self.assertEqual(detail_page.children[0].className, "govuk-back-link app-preserve-scroll-link")
        self.assertIn("Unexpected formula", str(detail_page))
        self.assertIn("final.xlsx has 1 finding", str(detail_page))
        self.assertIn("A formula was used where a value was expected.", str(detail_page))
        self.assertNotIn("govuk-notification-banner", str(detail_page))
        self.assertIn("Back to validation results", str(detail_page))

        not_run_detail = build_public_flow_page("results/formula_error", context, result)
        self.assertIn("This check could not be run", str(not_run_detail))
        self.assertIn("No cached formula result is available.", str(not_run_detail))
        self.assertIn("Sheet Quarterly_Data: No cached formula result is available.", str(not_run_detail))

    def test_unknown_result_detail_returns_to_canonical_success_route(self):
        context = FlowContext(
            state=FlowState.SUCCEEDED,
            submission=SampleSubmissionRepository.SAMPLE,
            workbook_filename="final.xlsx",
        )
        page = build_public_flow_page(
            "results/unknown_check",
            context,
            {"status": "passed", "outcomes": [], "events": []},
        )

        markup = str(page)
        self.assertIn("href='/public-flow/success'", markup)
        self.assertNotIn("/public-flow/succeeded", markup)

    def test_rule_details_use_the_requested_findings_columns_and_explanations(self):
        context = FlowContext(
            state=FlowState.NEEDS_CHANGES,
            submission=SampleSubmissionRepository.SAMPLE,
            workbook_filename="final.xlsx",
        )
        cases = (
            (
                "sheet_structure",
                "Structure difference",
                [
                    {
                        "type": "error", "sheet_name": "G1", "cell_reference": None,
                        "actual_value": "7 rows, 1 column", "expected_value": "5 rows, 6 columns",
                        "description": "2 rows were added and 5 columns were removed.",
                    },
                    {
                        "type": "error", "sheet_name": "H2", "cell_reference": None,
                        "actual_value": "Sheet H2", "expected_value": "No sheet",
                        "description": "Unexpected sheet was added.",
                    },
                    {
                        "type": "error", "sheet_name": "J3", "cell_reference": None,
                        "actual_value": "No sheet", "expected_value": "Sheet J3",
                        "description": "Expected sheet was removed.",
                    },
                ],
                ["Sheet", "Expected", "Found", "Explanation"],
                [
                    ["G1", "5 rows, 6 columns", "7 rows, 1 column", "2 rows were added and 5 columns were removed."],
                    ["H2", "No sheet", "Sheet H2", "Unexpected sheet was added."],
                    ["J3", "Sheet J3", "No sheet", "Expected sheet was removed."],
                ],
            ),
            (
                "formula_error",
                "Formula error",
                [
                    {
                        "type": "error", "sheet_name": "A1", "cell_reference": "B1",
                        "actual_value": "#DIV/0!", "expected_value": None,
                        "description": "Excel error value found: #DIV/0!",
                    },
                    {
                        "type": "not_run", "sheet_name": "A3", "cell_reference": "F3",
                        "actual_value": None, "expected_value": None,
                        "description": "Formula result is unavailable because the workbook has no cached value",
                    },
                ],
                ["Sheet", "Cell", "Error", "Explanation"],
                [
                    ["A1", "B1", "#DIV/0!", "Cached formula returns an error."],
                    ["A3", "F3", "No cached value", "Recalculate the workbook to update the formula output."],
                ],
            ),
            (
                "formula_difference",
                "Formula difference",
                [
                    {"type": "error", "sheet_name": "A1", "cell_reference": "B2", "expected_value": "=SUM(A1:A2)", "actual_value": "=A1+A2", "description": "Formula changed"},
                    {"type": "error", "sheet_name": "A3", "cell_reference": "F4", "expected_value": "=A1", "actual_value": "15", "description": "Formula removed"},
                    {"type": "error", "sheet_name": "Input_O1", "cell_reference": "AB21", "expected_value": "1002", "actual_value": "=1002", "description": "Formula added"},
                ],
                ["Sheet", "Cell", "Expected", "Found", "Explanation"],
                [
                    ["A1", "B2", "=SUM(A1:A2)", "=A1+A2", "Formula changed."],
                    ["A3", "F4", "=A1", "15", "Formula removed."],
                    ["Input_O1", "AB21", "1002", "=1002", "Formula added."],
                ],
            ),
            (
                "unexpected_formula",
                "Unexpected formula",
                [
                    {
                        "type": "error", "sheet_name": "Inputs", "cell_reference": "H13",
                        "actual_value": "=SUM(B12:C12)", "expected_value": "user-entered value",
                        "description": "Formula found in configured input cell",
                    },
                ],
                ["Sheet", "Cell", "Formula found", "Explanation"],
                [["Inputs", "H13", "=SUM(B12:C12)", "A formula was used where a value was expected."]],
            ),
        )

        for rule_code, label, events, expected_headers, expected_rows in cases:
            with self.subTest(rule_code=rule_code):
                result = {
                    "status": "failed",
                    "error_count": sum(item["type"] == "error" for item in events),
                    "warning_count": 0,
                    "outcomes": [{
                        "rule_code": rule_code, "label": label, "status": "issues",
                        "issue_count": len(events), "processed_count": 12,
                    }],
                    "events": [
                        {"rule_code": rule_code, "rule_label": label, **event}
                        for event in events
                    ],
                }
                page = build_public_flow_page(f"results/{rule_code}", context, result)
                status_table = page.children[4]
                findings_table = page.children[6]
                self.assertEqual(_table_headers(status_table), ["Status", "Issues"])
                self.assertEqual(_table_headers(findings_table), expected_headers)
                self.assertEqual(_table_rows(findings_table), expected_rows)

    def test_transition_rejects_events_that_are_invalid_for_current_state(self):
        with self.assertRaises(InvalidTransition):
            transition(FlowContext(), TransitionEvent.CONTINUE_TO_UPLOAD)

    def test_cancel_transition_returns_to_upload_with_no_job_or_filename(self):
        context = FlowContext(
            state=FlowState.VALIDATING,
            workbook_filename="final.xlsx",
            validation_job_id="job-123",
        )

        cancelled = transition(context, TransitionEvent.CANCEL_VALIDATION)

        self.assertEqual(cancelled.state, FlowState.UPLOAD_WORKBOOK)
        self.assertEqual(cancelled.validation_job_id, "")
        self.assertEqual(cancelled.workbook_filename, "")


if __name__ == "__main__":
    unittest.main()
