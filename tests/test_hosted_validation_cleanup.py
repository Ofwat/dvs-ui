from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
import unittest

from services.azure_basic_validation_jobs import AzureBasicValidationJobs


class FakeConnection:
    def __init__(self, expired_jobs=(), stale_uploads=()):
        self.expired_jobs = list(expired_jobs)
        self.stale_uploads = list(stale_uploads)
        self.statements = []

    def execute(self, statement, parameters=None):
        sql = str(statement)
        self.statements.append((sql, parameters or {}))
        if "status='uploading'" in sql and sql.startswith("SELECT"):
            return SimpleNamespace(fetchall=lambda: self.stale_uploads)
        if sql.startswith("SELECT job_id,candidate_blob,template_blob"):
            return SimpleNamespace(fetchall=lambda: self.expired_jobs)
        return SimpleNamespace(rowcount=1)


class FakeEngine:
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def begin(self):
        yield self.connection


class FakeBlobContainer:
    def __init__(self, failures=()):
        self.failures = set(failures)
        self.deleted = []

    def delete_blob(self, name, delete_snapshots):
        if name in self.failures:
            raise OSError("temporary Blob service failure")
        self.deleted.append(name)


class HostedValidationCleanupTests(unittest.TestCase):
    def make_jobs(self, *, expired_jobs=(), stale_uploads=(), failures=()):
        jobs = AzureBasicValidationJobs.__new__(AzureBasicValidationJobs)
        jobs._engine = FakeEngine(FakeConnection(expired_jobs, stale_uploads))
        jobs._container = FakeBlobContainer(failures)
        return jobs

    def test_expiry_removes_blob_objects_before_deleting_the_job_reference(self):
        expired = SimpleNamespace(
            job_id="job-1",
            candidate_blob="job-1/candidate",
            template_blob="job-1/template",
        )
        stale = SimpleNamespace(
            candidate_blob="job-2/candidate",
            template_blob="job-2/template",
        )
        jobs = self.make_jobs(expired_jobs=(expired,), stale_uploads=(stale,))

        jobs._purge_expired()

        self.assertEqual(
            jobs._container.deleted,
            [
                "job-2/candidate", "job-2/template",
                "job-1/candidate", "job-1/template",
            ],
        )
        statements = [sql for sql, _ in jobs._engine.connection.statements]
        self.assertTrue(any("DELETE FROM dbo.validation_jobs WHERE job_id=:job" in sql for sql in statements))

    def test_failed_blob_deletion_keeps_expired_job_for_a_later_cleanup_retry(self):
        expired = SimpleNamespace(
            job_id="job-1",
            candidate_blob="job-1/candidate",
            template_blob="job-1/template",
        )
        jobs = self.make_jobs(expired_jobs=(expired,), failures=("job-1/template",))

        jobs._purge_expired()

        statements = [sql for sql, _ in jobs._engine.connection.statements]
        self.assertFalse(any("DELETE FROM dbo.validation_jobs WHERE job_id=:job" in sql for sql in statements))
        self.assertIn("job-1/candidate", jobs._container.deleted)
        self.assertNotIn("job-1/template", jobs._container.deleted)


if __name__ == "__main__":
    unittest.main()
