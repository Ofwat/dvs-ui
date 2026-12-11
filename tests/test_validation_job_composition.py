from __future__ import annotations

import json
import unittest

from services.local_basic_validation_jobs import LocalBasicValidationJobs
from services.validation_job_composition import build_validation_jobs
from services.azure_basic_validation_jobs import validation_queue_message


class ValidationJobCompositionTests(unittest.TestCase):
    def test_local_mode_uses_local_jobs_without_cloud_settings(self):
        jobs = build_validation_jobs("local")
        try:
            self.assertIsInstance(jobs, LocalBasicValidationJobs)
        finally:
            jobs.shutdown()

    def test_local_mode_selection_is_case_insensitive(self):
        jobs = build_validation_jobs("LOCAL")
        try:
            self.assertIsInstance(jobs, LocalBasicValidationJobs)
        finally:
            jobs.shutdown()

    def test_queue_message_is_versioned_and_contains_only_opaque_reference(self):
        job_id = "a" * 32
        message = json.loads(validation_queue_message(job_id))

        self.assertEqual(message, {
            "message_type": "validation.requested",
            "schema_version": 1,
            "message_id": job_id,
            "job_id": job_id,
        })
        self.assertNotIn("owner_id", message)
        self.assertNotIn("contents", message)

    def test_queue_message_rejects_non_opaque_job_ids(self):
        with self.assertRaises(ValueError):
            validation_queue_message("not-an-opaque-id")


if __name__ == "__main__":
    unittest.main()
