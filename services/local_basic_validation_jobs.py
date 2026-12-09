"""Bounded local validation processes with owner-scoped cancellation."""

from __future__ import annotations

import multiprocessing
import logging
from multiprocessing.connection import Connection
from pathlib import Path
import shutil
import tempfile
from threading import Event, Lock, Thread
from time import monotonic, sleep
from typing import Any
from uuid import uuid4

from application.basic_validation import BasicValidationJobs
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationRequest,
)
from services.basic_validation import validate_basic_workbooks


_RESULT_TTL_SECONDS = 600
_MAX_OUTSTANDING_JOBS = 2
_SERVICE_ERROR = {
    "status": "service_error",
    "message": "We could not complete validation. Try again. Your uploaded workbooks were removed.",
}
_LOGGER = logging.getLogger(__name__)


def _remove_working_directory(path: str | Path | None) -> bool:
    if not path:
        return True
    for attempt in range(4):
        try:
            shutil.rmtree(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if attempt == 3:
                _LOGGER.exception("Could not remove validation temporary directory")
                return False
            sleep(0.05 * (attempt + 1))
    return False


def _run_validation(request: BasicValidationRequest, working_directory: str) -> dict[str, Any]:
    return validate_basic_workbooks(
        request,
        working_directory=working_directory,
    ).to_dict()


def _run_validation_process(
    request: BasicValidationRequest,
    working_directory: str,
    result_sender: Connection,
) -> None:
    """Run one isolated validation and always clean its job directory."""
    result = dict(_SERVICE_ERROR)
    try:
        try:
            result = _run_validation(request, working_directory)
        except BasicValidationInputError as exc:
            result = {"status": "input_error", "message": str(exc), "field": exc.field}
        except Exception:
            result = dict(_SERVICE_ERROR)
    finally:
        _remove_working_directory(working_directory)
    try:
        result_sender.send(result)
    finally:
        result_sender.close()


class LocalBasicValidationJobs(BasicValidationJobs):
    """Local process adapter; each bounded job has an independently cancellable worker."""

    def __init__(self, *, process_context=None) -> None:
        self._context = process_context or multiprocessing.get_context("spawn")
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = Lock()

    def _close_job_resources(self, job: dict[str, Any]) -> None:
        connection = job.get("connection")
        if connection is not None:
            connection.close()
            job["connection"] = None
        process = job.get("process")
        if process is not None and not process.is_alive():
            process.join(timeout=0)
            process.close()
            job["process"] = None

    def _purge_expired(self, now: float) -> None:
        expired = [
            job_id
            for job_id, job in self._jobs.items()
            if job["expires_at"] is not None and job["expires_at"] <= now
        ]
        for job_id in expired:
            job = self._jobs.pop(job_id)
            self._remove_job_directory(job)
            self._close_job_resources(job)

    def _remove_job_directory(self, job: dict[str, Any]) -> None:
        working_directory = job.get("working_directory")
        if _remove_working_directory(working_directory):
            job["working_directory"] = None

    def _retain_result(self, job: dict[str, Any], result: dict[str, Any]) -> None:
        process = job.get("process")
        if process is not None and process.is_alive():
            process.join(timeout=2)
        self._remove_job_directory(job)
        job["result"] = result
        job["expires_at"] = monotonic() + _RESULT_TTL_SECONDS
        self._close_job_resources(job)

    def _collect_result(self, job: dict[str, Any]) -> bool:
        connection = job.get("connection")
        process = job.get("process")
        if connection is not None and connection.poll():
            try:
                result = connection.recv()
            except (EOFError, OSError):
                result = dict(_SERVICE_ERROR)
            self._retain_result(job, result if isinstance(result, dict) else dict(_SERVICE_ERROR))
            return True

        if process is not None and not process.is_alive():
            process.join()
            self._retain_result(job, dict(_SERVICE_ERROR))
            return True
        return False

    def _start_process(
        self,
        job_id: str,
        request: BasicValidationRequest,
        working_directory: str,
        result_sender: Connection,
    ) -> None:
        process = self._context.Process(
            target=_run_validation_process,
            args=(request, working_directory, result_sender),
            daemon=True,
        )
        try:
            process.start()
        except Exception:
            result_sender.close()
            _LOGGER.exception("Could not start local validation worker")
            with self._lock:
                job = self._jobs.get(job_id)
                if job is not None:
                    job["start_event"].set()
                    job["starter"] = None
                    if job["result"] is None:
                        self._remove_job_directory(job)
                        self._close_job_resources(job)
                        job["result"] = dict(_SERVICE_ERROR)
                        job["expires_at"] = monotonic() + _RESULT_TTL_SECONDS
                else:
                    _remove_working_directory(working_directory)
            return

        result_sender.close()
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                cancelled = True
            else:
                job["process"] = process
                job["starter"] = None
                job["start_event"].set()
                cancelled = job["result"] is not None and job["result"].get("status") == "cancelled"
                completed = job["result"] is not None

        if job is None or cancelled or completed:
            if process.is_alive():
                process.terminate()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)
            _remove_working_directory(working_directory)
            if not process.is_alive():
                process.close()

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str:
        with self._lock:
            now = monotonic()
            self._purge_expired(now)
            if any(
                job["owner_id"] == owner_id and job["result"] is None
                for job in self._jobs.values()
            ):
                raise BasicValidationBusyError("This user already has a validation in progress.")
            active = sum(job["result"] is None for job in self._jobs.values())
            if active >= _MAX_OUTSTANDING_JOBS:
                raise BasicValidationBusyError("The local validation capacity is full.")

            job_id = uuid4().hex
            working_directory = tempfile.mkdtemp(prefix=f"dvs-validation-{job_id[:8]}-")
            result_receiver, result_sender = self._context.Pipe(duplex=False)
            job = {
                "owner_id": owner_id,
                "process": None,
                "starter": None,
                "start_event": Event(),
                "connection": result_receiver,
                "working_directory": working_directory,
                "result": None,
                "expires_at": None,
            }
            starter = Thread(
                target=self._start_process,
                args=(job_id, request, working_directory, result_sender),
                name=f"dvs-validation-start-{job_id[:8]}",
                daemon=True,
            )
            job["starter"] = starter
            self._jobs[job_id] = job
            try:
                starter.start()
            except Exception:
                self._jobs.pop(job_id, None)
                result_receiver.close()
                result_sender.close()
                _remove_working_directory(working_directory)
                raise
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
            if self._collect_result(job):
                return True, job["result"]
            return False, None

    def cancel(self, owner_id: str, job_id: str) -> bool:
        """Stop an active owner's isolated process and remove its temporary files."""
        with self._lock:
            now = monotonic()
            self._purge_expired(now)
            job = self._jobs.get(job_id)
            if job is None or job["owner_id"] != owner_id:
                return False
            if job["result"] is not None:
                return job["result"].get("status") == "cancelled"
            if self._collect_result(job):
                return False

            process = job.get("process")
            if process is not None and process.is_alive():
                process.terminate()
                process.join(timeout=2)
                if process.is_alive():
                    process.kill()
                    process.join(timeout=2)
            self._remove_job_directory(job)
            self._close_job_resources(job)
            job["result"] = {
                "status": "cancelled",
                "message": "Validation was cancelled. Upload your workbook again to start a new validation.",
            }
            job["expires_at"] = monotonic() + _RESULT_TTL_SECONDS
            return True

    def shutdown(self) -> None:
        """Stop local validation workers and clean their scratch directories."""
        starters = []
        with self._lock:
            for job in self._jobs.values():
                starter = job.get("starter")
                if starter is not None:
                    starters.append(starter)
                process = job.get("process")
                if job["result"] is None and process is not None and process.is_alive():
                    process.terminate()
                    process.join(timeout=2)
                    if process.is_alive():
                        process.kill()
                        process.join(timeout=2)
                elif job["result"] is None:
                    job["result"] = {
                        "status": "cancelled",
                        "message": "Validation was cancelled because the local service stopped.",
                    }
                working_directory = job.get("working_directory")
                if working_directory:
                    self._remove_job_directory(job)
                self._close_job_resources(job)
            self._jobs.clear()
        for starter in starters:
            starter.join(timeout=2)
