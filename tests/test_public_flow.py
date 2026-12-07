from __future__ import annotations

import base64
import unittest

from public_flow import (
    DemoPublicFlow,
    DemoSubmissionRepository,
    DemoWorkbookValidator,
    FlowContext,
    FlowState,
    InvalidTransition,
    Submission,
    TransitionEvent,
    transition,
)
from public_flow.demo_template import build_demo_template


class FakeSubmissionRepository:
    def __init__(self, submission: Submission | None):
        self.submission = submission

    def find(self, submission_id: str) -> Submission | None:
        return self.submission if submission_id == self.submission.submission_id else None


class PublicFlowTests(unittest.TestCase):
    def setUp(self):
        self.flow = DemoPublicFlow(DemoSubmissionRepository(), DemoWorkbookValidator())
        self.context = self.flow.start()

    def test_sample_success_path_is_a_sequence_of_explicit_states(self):
        context = self.flow.submit_submission_id(self.context, " aaaa-bbbb-cccc-1234 ")
        self.assertEqual(context.state, FlowState.SUBMISSION_FOUND)
        self.assertEqual(context.submission.company_name, "Anglian Water")

        context = self.flow.continue_to_upload(context)
        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)

        template = build_demo_template()
        contents = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(template).decode()
        context = self.flow.submit_workbook(context, "completed.xlsx", contents)
        self.assertEqual(context.state, FlowState.SUCCEEDED)
        self.assertEqual(context.workbook_filename, "completed.xlsx")

    def test_unknown_id_returns_to_entry_state_with_error(self):
        context = self.flow.submit_submission_id(self.context, "not-a-submission")
        self.assertEqual(context.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertIn("not valid", context.error)

    def test_invalid_upload_returns_to_upload_state_with_error(self):
        context = self.flow.submit_submission_id(self.context, "aaaa-bbbb-cccc-1234")
        context = self.flow.continue_to_upload(context)
        context = self.flow.submit_workbook(context, "workbook.xlsx", "not an xlsx")
        self.assertEqual(context.state, FlowState.UPLOAD_WORKBOOK)
        self.assertIn("could not be opened", context.error)

    def test_application_uses_injected_repository_and_validator(self):
        expected = Submission("id-1", "Process", "Period", "Company", "template.xlsx")

        class PassingValidator:
            def validate(self, filename: str, contents: str) -> None:
                self.assertions.append((filename, contents))

            def __init__(self):
                self.assertions = []

        validator = PassingValidator()
        flow = DemoPublicFlow(FakeSubmissionRepository(expected), validator)
        context = flow.start()
        context = flow.submit_submission_id(context, "id-1")
        self.assertEqual(context.submission, expected)
        context = flow.continue_to_upload(context)
        context = flow.submit_workbook(context, "file.xlsx", "encoded-content")

        self.assertEqual(context.state, FlowState.SUCCEEDED)
        self.assertEqual(validator.assertions, [("file.xlsx", "encoded-content")])

    def test_blank_id_is_rejected_without_leaving_entry_state(self):
        context = self.flow.submit_submission_id(self.context, "   ")
        self.assertEqual(context.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertEqual(context.error, "Enter your submission ID.")

    def test_transition_rejects_events_that_are_invalid_for_current_state(self):
        with self.assertRaises(InvalidTransition):
            transition(FlowContext(), TransitionEvent.CONTINUE_TO_UPLOAD)

    def test_context_round_trips_through_session_safe_json_data(self):
        context = self.flow.submit_submission_id(self.context, "aaaa-bbbb-cccc-1234")
        restored = FlowContext.from_dict(context.to_dict())
        self.assertEqual(restored, context)


if __name__ == "__main__":
    unittest.main()
