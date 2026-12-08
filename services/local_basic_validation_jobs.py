"""Single-process local job adapter for the basic validation application API.

Replace this adapter with a durable job repository and queue consumer when the
hosted queue is introduced. Job ownership is enforced here so the web callback
never gets another browser session's result.
"""

from __future__ import annotations

from concurrent.futures import Future, ProcessPoolExecutor
from threading import Lock
from time import monotonic
from typing import Any
from uuid import uuid4

from application.basic_validation import BasicValidationJobs
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationRequest,
)
from services.basic_validation import (
    validate_basic_workbooks,
)


_RESULT_TTL_SECONDS = 600
_MAX_OUTSTANDING_JOBS = 2


def _run_validation(request: BasicValidationRequest) -> dict[str, Any]:
    return validate_basic_workbooks(request).to_dict()


class LocalBasicValidationJobs(BasicValidationJobs):
    """In-memory process-pool adapter for local and single-worker development."""

    def __init__(self, *, executor: ProcessPoolExecutor | None = None) -> None:
        self._executor = executor or ProcessPoolExecutor(max_workers=1)
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = Lock()

    def _purge_expired(self, now: float) -> None:
        expired = [
            job_id
            for job_id, job in self._jobs.items()
            if job["expires_at"] is not None and job["expires_at"] <= now
        ]
        for job_id in expired:
            del self._jobs[job_id]

    def _retain_result(self, job_id: str, future: Future) -> None:
        try:
            result = future.result()
        except BasicValidationInputError as exc:
            result = {"status": "input_error", "message": str(exc), "field": exc.field}
        except Exception:
            result = {
                "status": "service_error",
                "message": "We could not complete validation. Try again. Your uploaded workbooks were removed.",
            }
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job["future"] = None
            job["result"] = result
            job["expires_at"] = monotonic() + _RESULT_TTL_SECONDS

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str:
        with self._lock:
            now = monotonic()
            self._purge_expired(now)
            if any(
                job["owner_id"] == owner_id and job["expires_at"] is None
                for job in self._jobs.values()
            ):
                raise BasicValidationBusyError("This user already has a validation in progress.")
            active = sum(job["expires_at"] is None for job in self._jobs.values())
            if active >= _MAX_OUTSTANDING_JOBS:
                raise BasicValidationBusyError("The local validation capacity is full.")
            job_id = uuid4().hex
            future = self._executor.submit(_run_validation, request)
            self._jobs[job_id] = {
                "owner_id": owner_id,
                "future": future,
                "result": None,
                "expires_at": None,
            }
        future.add_done_callback(lambda completed: self._retain_result(job_id, completed))
        return job_id

    def poll(self, owner_id: str, job_id: str) -> tuple[bool, dict[str, Any] | None]:
        with self._lock:
            now = monotonic()
            self._purge_expired(now)
            job = self._jobs.get(job_id)
            if job is None or job["owner_id"] != owner_id:
                return True, {
                    "status": "service_error",
                    "message": "We could not find this validation. Upload your workbooks and try again.",
                }
            if job["result"] is not None:
                return True, job["result"]
            future: Future = job["future"]
            if not future.done():
                return False, None
        self._retain_result(job_id, future)
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job["owner_id"] != owner_id:
                return True, {
                    "status": "service_error",
                    "message": "We could not find this validation. Upload your workbooks and try again.",
                }
            return True, job["result"]

