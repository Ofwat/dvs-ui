from concurrent.futures import Future
import unittest

from application.basic_validation import BasicValidationApplication
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationRequest,
)
from services.local_basic_validation_jobs import LocalBasicValidationJobs


class FakeExecutor:
    def __init__(self):
        self.future = Future()

    def submit(self, fn, request):
        return self.future


class LocalBasicValidationJobTests(unittest.TestCase):
    def test_application_rejects_invalid_input_before_job_handover(self):
        class JobsSpy:
            submitted = False

            def submit(self, owner_id, request):
                self.submitted = True
                return "job-id"

            def poll(self, owner_id, job_id):
                return False, None

        jobs = JobsSpy()
        api = BasicValidationApplication(jobs)
        with self.assertRaises(BasicValidationInputError) as error:
            api.start("browser:alice", BasicValidationRequest(None, None, None, None, ()))

        self.assertEqual(error.exception.field, "candidate_upload")
        self.assertFalse(jobs.submitted)

    def test_job_can_only_be_polled_by_its_owner(self):
        executor = FakeExecutor()
        jobs = LocalBasicValidationJobs(executor=executor)
        request = BasicValidationRequest(None, None, None, None, ())

        job_id = jobs.submit("browser:alice", request)
        complete, result = jobs.poll("browser:bob", job_id)

        self.assertTrue(complete)
        self.assertEqual(result["status"], "service_error")
        self.assertIn("could not find", result["message"])
        self.assertFalse(jobs.poll("browser:alice", job_id)[0])
        with self.assertRaises(BasicValidationBusyError):
            jobs.submit("browser:alice", request)
        jobs.submit("browser:bob", request)

    def test_completed_job_releases_the_future_and_retains_only_result(self):
        executor = FakeExecutor()
        jobs = LocalBasicValidationJobs(executor=executor)
        job_id = jobs.submit("browser:alice", BasicValidationRequest(None, None, None, None, ()))

        executor.future.set_result({"status": "passed"})
        complete, result = jobs.poll("browser:alice", job_id)

        self.assertTrue(complete)
        self.assertEqual(result, {"status": "passed"})
        self.assertIsNone(jobs._jobs[job_id]["future"])


if __name__ == "__main__":
    unittest.main()
