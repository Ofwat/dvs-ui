from __future__ import annotations

import base64
from io import BytesIO
import unittest

from openpyxl import load_workbook

from application.basic_validation import BasicValidationApplication
from application.basic_validation_models import DEFAULT_BASIC_CHECKS, BasicValidationRequest
from public_flow import (
    FlowContext,
    FlowState,
    InvalidTransition,
    ManagedPublicFlow,
    SampleSubmissionRepository,
    SampleTemplateRepository,
    TransitionEvent,
    transition,
)
from public_flow.demo_template import build_demo_template
from services.basic_validation import validate_basic_workbooks


def _upload(contents: bytes) -> str:
    encoded = base64.b64encode(contents).decode("ascii")
    return f"data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,{encoded}"


class InlineValidationJobs:
    def __init__(self):
        self.owner_id = None
        self.result = None
        self.request = None
        self.fail_on_submit = False

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str:
        if self.fail_on_submit:
            raise RuntimeError("simulated validation service failure")
        self.owner_id = owner_id
        self.request = request
        self.result = validate_basic_workbooks(request).to_dict()
        return "job-123"

    def poll(self, owner_id: str, job_id: str):
        if owner_id != self.owner_id or job_id != "job-123":
            return True, {"status": "service_error", "message": "Validation not found."}
        return True, self.result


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

        self.assertEqual(context.state, FlowState.VALIDATING)
        self.assertEqual(context.validation_job_id, "job-123")
        self.assertNotIn("contents", context.to_dict())
        self.assertEqual(self.jobs.owner_id, self.owner_id)
        self.assertEqual(self.jobs.request.selected_checks, DEFAULT_BASIC_CHECKS)

        context = self.flow.poll_validation(context, self.owner_id)

        self.assertEqual(context.state, FlowState.SUCCEEDED)
        self.assertNotIn("validation_result", context.to_dict())
        result = self.flow.get_validation_result(self.owner_id, context.validation_job_id)
        self.assertEqual(
            [item["rule_code"] for item in result["outcomes"]],
            list(DEFAULT_BASIC_CHECKS),
        )
        self.assertTrue(all(item["status"] == "passed" for item in result["outcomes"]))
        self.assertEqual(
            self.flow.get_validation_result("browser:bob", context.validation_job_id)["status"],
            "service_error",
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
            any(event["rule_code"] == "unexpected_formula" for event in result["events"])
        )

        context = transition(context, TransitionEvent.UPLOAD_CORRECTED_WORKBOOK)

        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        self.assertEqual(context.validation_job_id, "")
        self.assertEqual(context.workbook_filename, "")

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

    def test_unknown_id_returns_to_entry_state_with_error(self):
        context = self.flow.find_submission(self.context, self.owner_id, "not-a-submission")
        self.assertEqual(context.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertIn("not valid", context.error)

    def test_closed_submission_stops_before_workbook_upload(self):
        context = self.flow.find_submission(self.context, self.owner_id, "dddd-eeee-ffff-2343")
        self.assertEqual(context.state, FlowState.SUBMISSION_CLOSED)
        self.assertEqual(context.submission.status, "closed")

    def test_blank_id_is_rejected_without_leaving_entry_state(self):
        context = self.flow.find_submission(self.context, self.owner_id, "   ")
        self.assertEqual(context.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertEqual(context.error, "Enter your submission ID.")

    def test_invalid_upload_returns_to_upload_state_with_error(self):
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "workbook.xlsm", "not an xlsx"
        )
        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        self.assertIn(".xlsx", context.error)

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

    def test_uppercase_xlsx_extension_is_accepted(self):
        context = self.flow.submit_workbook(
            self._to_upload(), self.owner_id, "completed.XLSX", _upload(build_demo_template())
        )
        self.assertEqual(context.state, FlowState.VALIDATING)

    def test_context_round_trips_through_session_safe_json_data(self):
        context = self.flow.find_submission(self.context, self.owner_id, "aaaa-bbbb-cccc-1234")
        restored = FlowContext.from_dict(context.to_dict())
        self.assertEqual(restored, context)

    def test_transition_rejects_events_that_are_invalid_for_current_state(self):
        with self.assertRaises(InvalidTransition):
            transition(FlowContext(), TransitionEvent.CONTINUE_TO_UPLOAD)


if __name__ == "__main__":
    unittest.main()
