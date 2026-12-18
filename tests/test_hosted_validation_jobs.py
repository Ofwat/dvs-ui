from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
import unittest

from services.azure_basic_validation_jobs import AzureBasicValidationJobs


class FakeConnection:
    def __init__(self, *, poll_row=None, blobs=None):
        self.poll_row = poll_row
        self.blobs = blobs
        self.statements = []

    def execute(self, statement, parameters=None):
        sql = str(statement)
        parameters = parameters or {}
        self.statements.append((sql, parameters))
        if sql.startswith("SELECT status,result_json,error_code,error_message,progress_stage"):
            return SimpleNamespace(first=lambda: self.poll_row)
        if sql.startswith("SELECT candidate_blob,template_blob"):
            return SimpleNamespace(first=lambda: self.blobs)
        return SimpleNamespace(rowcount=1)


class FakeEngine:
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def connect(self):
        yield self.connection

    @contextmanager
    def begin(self):
        yield self.connection


class FakeBlobContainer:
    def __init__(self):
        self.deleted = []

    def delete_blob(self, name, delete_snapshots):
        self.deleted.append(name)


class HostedValidationJobTests(unittest.TestCase):
    def make_jobs(self, connection):
        jobs = AzureBasicValidationJobs.__new__(AzureBasicValidationJobs)
        jobs._engine = FakeEngine(connection)
        jobs._container = FakeBlobContainer()
        return jobs

    def test_poll_treats_uploading_reservation_as_active_work(self):
        jobs = self.make_jobs(
            FakeConnection(
                poll_row=("uploading", None, None, None, "checking_workbooks", False)
            )
        )

        poll = jobs.poll("owner-a", "job-1")

        self.assertFalse(poll.complete)
        self.assertEqual(poll.stage, "checking_workbooks")

    def test_cancel_stops_owner_scoped_job_while_upload_is_in_progress(self):
        connection = FakeConnection(blobs=("job-1/candidate", "job-1/template"))
        jobs = self.make_jobs(connection)

        cancelled = jobs.cancel("owner-a", "job-1")

        self.assertTrue(cancelled)
        update, parameters = connection.statements[0]
        self.assertIn("status IN ('uploading','queued','running')", update)
        self.assertEqual(parameters["owner"], "owner-a")
        self.assertEqual(parameters["job"], "job-1")
        self.assertEqual(
            jobs._container.deleted,
            ["job-1/candidate", "job-1/template"],
        )


if __name__ == "__main__":
    unittest.main()
