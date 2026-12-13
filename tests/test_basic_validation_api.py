from __future__ import annotations

import unittest

from application.basic_validation import BasicValidationApplication
from application.basic_validation_models import (
    BasicCheckOutcome,
    BasicValidationJobError,
    BasicValidationPoll,
    BasicValidationRequest,
    BasicValidationResult,
)


def _result() -> BasicValidationResult:
    return BasicValidationResult(
        status="passed",
        candidate_filename="final.xlsx",
        template_filename="template.xlsx",
        selected_count=1,
        error_count=0,
        warning_count=0,
        complete=True,
        outcomes=(BasicCheckOutcome("formula_error", "Formula error", "passed", 0, 3),),
        events=(),
        fill_colour_count=0,
    )


class JobsFake:
    def __init__(self):
        self.owner_id = None
        self.job_id = None
        self.request = None
        self.validated_request = None
        self.operation_id = None
        self.existing_job_id = None
        self.poll_result = BasicValidationPoll(complete=False)
        self.cancelled = False

    def submit(self, owner_id, request):
        self.owner_id = owner_id
        self.request = request
        return "opaque-job-id"

    def find_operation(self, owner_id, operation_id):
        self.owner_id = owner_id
        self.operation_id = operation_id
        return self.existing_job_id

    def replace(self, owner_id, request, operation_id=None):
        self.operation_id = operation_id
        return self.submit(owner_id, request)

    def validate_request(self, request):
        self.validated_request = request

    def poll(self, owner_id, job_id):
        self.owner_id = owner_id
        self.job_id = job_id
        return self.poll_result

    def cancel(self, owner_id, job_id):
        self.owner_id = owner_id
        self.job_id = job_id
        self.cancelled = True
        return True


class BasicValidationApiContractTests(unittest.TestCase):
    def test_application_hands_typed_request_and_owner_to_jobs_port(self):
        jobs = JobsFake()
        api = BasicValidationApplication(jobs)
        request = BasicValidationRequest(None, None, None, None, ())

        job_id = api.start("user:tenant:user", request)

        self.assertEqual(job_id, "opaque-job-id")
        self.assertEqual(jobs.owner_id, "user:tenant:user")
        self.assertIs(jobs.validated_request, request)
        self.assertIs(jobs.request, request)

    def test_application_passes_optional_operation_id_across_jobs_api(self):
        jobs = JobsFake()
        api = BasicValidationApplication(jobs)
        request = BasicValidationRequest(None, None, None, None, ())

        api.start("user:tenant:user", request, operation_id="a" * 32)

        self.assertEqual(jobs.operation_id, "a" * 32)

    def test_application_returns_existing_job_before_revalidating_same_operation(self):
        jobs = JobsFake()
        jobs.existing_job_id = "already-accepted-job"
        api = BasicValidationApplication(jobs)

        job_id = api.start(
            "user:tenant:user",
            BasicValidationRequest(None, None, None, None, ()),
            operation_id="b" * 32,
        )

        self.assertEqual(job_id, "already-accepted-job")
        self.assertIsNone(jobs.validated_request)

    def test_poll_returns_typed_pending_result_unchanged(self):
        jobs = JobsFake()
        api = BasicValidationApplication(jobs)
        pending = BasicValidationPoll(complete=False)
        jobs.poll_result = pending

        result = api.poll("user:tenant:user", "opaque-job-id")

        self.assertIs(result, pending)
        self.assertEqual(jobs.owner_id, "user:tenant:user")
        self.assertEqual(jobs.job_id, "opaque-job-id")

    def test_poll_contract_distinguishes_validation_result_from_job_error(self):
        passed = BasicValidationPoll(complete=True, result=_result())
        failed_service = BasicValidationPoll(
            complete=True,
            error=BasicValidationJobError("service_error", "Try again."),
        )

        self.assertEqual(passed.result.status, "passed")
        self.assertIsNone(passed.error)
        self.assertEqual(failed_service.error.code, "service_error")
        self.assertIsNone(failed_service.result)
        with self.assertRaises(ValueError):
            BasicValidationPoll(complete=True)
        with self.assertRaises(ValueError):
            BasicValidationPoll(complete=False, error=failed_service.error)

    def test_validation_result_serialization_round_trips_the_contract(self):
        expected = _result()

        restored = BasicValidationResult.from_dict(expected.to_dict())

        self.assertEqual(restored, expected)


if __name__ == "__main__":
    unittest.main()
