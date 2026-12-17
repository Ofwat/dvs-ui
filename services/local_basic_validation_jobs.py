"""Bounded local validation processes with owner-scoped cancellation."""

from __future__ import annotations

import logging
import multiprocessing
import os
from dataclasses import dataclass, field
from multiprocessing.connection import Connection
from pathlib import Path
import shutil
import tempfile
from threading import Event, Lock, Thread, current_thread
from time import monotonic, sleep, time
from typing import Any
from uuid import uuid4

from application.basic_validation import BasicValidationJobs
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationJobError,
    BasicValidationPoll,
    BasicValidationProgress,
    BasicValidationRequest,
    BasicValidationResult,
    BasicValidationStage,
    CHECKING_WORKBOOKS,
)
from services.basic_validation import validate_basic_request, validate_basic_workbooks
from services.validation_tempdirs import OWNER_PID_FILENAME


_RESULT_TTL_SECONDS = 600
_MAX_OUTSTANDING_JOBS = 2
_LOCAL_JOB_TIMEOUT_SECONDS = 30 * 60
_HOUSEKEEPING_INTERVAL_SECONDS = 1
_SERVICE_ERROR = BasicValidationJobError(
    "service_error",
    "We could not complete validation. Try again. Your uploaded workbooks were removed.",
)
_TIMEOUT_ERROR = BasicValidationJobError(
    "service_error",
    "The validation took too long and was stopped. Your uploaded workbooks were removed. Try again.",
)
_LOGGER = logging.getLogger(__name__)
_OWNER_PID_FILENAME = OWNER_PID_FILENAME
_UNOWNED_WORKDIR_GRACE_SECONDS = 300
_PROCESS_STARTED_AT = time()
_ORPHAN_CLEANUP_FAILURES: set[Path] = set()


@dataclass
class _LocalJob:
    job_id: str
    owner_id: str
    operation_id: str | None = None
    stage: BasicValidationStage = CHECKING_WORKBOOKS
    submitted_at: float = field(default_factory=monotonic)
    process: Any | None = None
    starter: Thread | None = None
    start_event: Event = field(default_factory=Event)
    connection: Connection | None = None
    working_directory: str | None = None
    result: BasicValidationResult | BasicValidationJobError | None = None
    expires_at: float | None = None
    timeout_stop_failed: bool = False
    cancel_requested: Event = field(default_factory=Event)


@dataclass(frozen=True)
class _StagedLocalRequest:
    """Small process payload; workbook data stays in the private job folder."""

    candidate_contents_path: str | None
    candidate_contents: str | None
    candidate_filename: str | None
    template_contents_path: str | None
    template_contents: str | None
    template_filename: str | None
    selected_checks: tuple[str, ...]


def _stage_local_request(request: BasicValidationRequest, working_directory: str) -> _StagedLocalRequest:
    directory = Path(working_directory)
    staged_contents: dict[str, tuple[str | None, str | None]] = {}
    for field_name in ("candidate", "template"):
        contents = getattr(request, f"{field_name}_contents")
        if isinstance(contents, str):
            path = directory / f"{field_name}-upload.txt"
            path.write_text(contents, encoding="utf-8")
            staged_contents[field_name] = (str(path), None)
        else:
            staged_contents[field_name] = (None, contents)
    return _StagedLocalRequest(
        candidate_contents_path=staged_contents["candidate"][0],
        candidate_contents=staged_contents["candidate"][1],
        candidate_filename=request.candidate_filename,
        template_contents_path=staged_contents["template"][0],
        template_contents=staged_contents["template"][1],
        template_filename=request.template_filename,
        selected_checks=tuple(request.selected_checks),
    )


def _restore_local_request(request: _StagedLocalRequest) -> BasicValidationRequest:
    def read_upload(path: str | None, fallback: str | None) -> str | None:
        if path is None:
            return fallback
        upload_path = Path(path)
        contents = upload_path.read_text(encoding="utf-8")
        upload_path.unlink(missing_ok=True)
        return contents

    return BasicValidationRequest(
        candidate_contents=read_upload(request.candidate_contents_path, request.candidate_contents),
        candidate_filename=request.candidate_filename,
        template_contents=read_upload(request.template_contents_path, request.template_contents),
        template_filename=request.template_filename,
        selected_checks=request.selected_checks,
    )


def _remove_working_directory(path: str | Path | None) -> bool:
    if not path:
        return True
    for attempt in range(4):
        try:
            shutil.rmtree(path)
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            if attempt == 3:
                _LOGGER.warning(
                    "Could not remove validation temporary directory (%s)",
                    type(exc).__name__,
                )
                return False
            sleep(0.05 * (attempt + 1))
    return False


def _process_is_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        if pid > 0xFFFFFFFF:
            return False
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return ctypes.get_last_error() == 5  # Access denied still means the process exists.
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return True


def _stop_process(process: Any, *, timeout: float = 2) -> bool:
    """Stop a worker despite process-exit races; return whether it is confirmed stopped."""
    if process is None:
        return True
    for action in ("terminate", "kill"):
        try:
            if not process.is_alive():
                process.join(timeout=0)
                return True
            getattr(process, action)()
            process.join(timeout=timeout)
        except (AssertionError, OSError, ValueError):
            # Process objects can become invalid between is_alive and terminate.
            _LOGGER.debug("Validation worker %s raced with process shutdown", action)
        except Exception:
            _LOGGER.debug("Could not %s local validation worker", action, exc_info=True)
        try:
            if not process.is_alive():
                return True
        except (AssertionError, OSError, ValueError):
            # A closed process handle means the worker has already been reaped.
            return True
        except Exception:
            _LOGGER.debug("Could not inspect local validation worker after %s", action, exc_info=True)
    return False


def _job_has_running_process(job: _LocalJob) -> bool:
    """Keep capacity reserved while a worker may still be running, even after an error."""
    if job.process is None:
        return False
    try:
        return job.process.is_alive()
    except Exception:
        # If process state is unknown, keep the slot reserved until cleanup confirms it.
        return True


def _cleanup_orphaned_workdirs(root: str | Path | None = None) -> None:
    """Remove job folders left by a stopped local app, without touching live instances."""
    work_root = Path(root or tempfile.gettempdir())
    try:
        candidates = (
            path
            for pattern in ("dvs-validation-*", "dvs-basic-validation-*")
            for path in work_root.glob(pattern)
        )
        for path in candidates:
            if path.is_symlink() or not path.is_dir():
                continue
            try:
                cache_key = path.resolve()
            except OSError:
                cache_key = path
            if cache_key in _ORPHAN_CLEANUP_FAILURES:
                continue

            def remove_orphan() -> None:
                if not _remove_working_directory(path):
                    # Retry on the next application launch rather than on every
                    # adapter instance in this process.
                    _ORPHAN_CLEANUP_FAILURES.add(cache_key)

            try:
                owner_pid = int((path / _OWNER_PID_FILENAME).read_text(encoding="ascii").strip())
            except (OSError, UnicodeError, ValueError):
                try:
                    if time() - path.stat().st_mtime > _UNOWNED_WORKDIR_GRACE_SECONDS:
                        remove_orphan()
                except OSError:
                    _LOGGER.warning("Could not inspect an unowned validation temporary folder")
                continue
            if owner_pid < 1:
                remove_orphan()
                continue
            try:
                created_at = path.stat().st_mtime
            except OSError:
                continue
            if (
                not _process_is_alive(owner_pid)
                or (owner_pid == os.getpid() and created_at < _PROCESS_STARTED_AT)
            ):
                remove_orphan()
    except OSError:
        _LOGGER.warning("Could not scan local validation temporary folders")


def _run_validation(
    request: BasicValidationRequest,
    working_directory: str,
    progress_callback=None,
) -> BasicValidationResult:
    return validate_basic_workbooks(
        request,
        working_directory=working_directory,
        progress_callback=progress_callback,
    )


def _run_validation_process(
    request: BasicValidationRequest | _StagedLocalRequest,
    working_directory: str,
    result_sender: Connection,
) -> None:
    """Run one isolated validation and always clean its job directory."""
    result: BasicValidationResult | BasicValidationJobError = _SERVICE_ERROR
    try:
        try:
            if isinstance(request, _StagedLocalRequest):
                request = _restore_local_request(request)

            def report_progress(stage: BasicValidationStage) -> None:
                try:
                    result_sender.send(BasicValidationProgress(stage))
                except (BrokenPipeError, EOFError, OSError):
                    _LOGGER.debug("Validation progress receiver closed before the worker finished")

            result = _run_validation(request, working_directory, report_progress)
        except BasicValidationInputError as exc:
            result = BasicValidationJobError("input_error", str(exc), exc.field)
        except Exception:
            result = _SERVICE_ERROR
    finally:
        _remove_working_directory(working_directory)
    try:
        result_sender.send(result)
    except (BrokenPipeError, EOFError, OSError):
        _LOGGER.debug("Validation result receiver closed before the worker finished")
    finally:
        try:
            result_sender.close()
        except (OSError, ValueError):
            pass


class LocalBasicValidationJobs(BasicValidationJobs):
    """Local process adapter; each bounded job has an independently cancellable worker."""

    def __init__(self, *, process_context=None, timeout_seconds: float = _LOCAL_JOB_TIMEOUT_SECONDS) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        _cleanup_orphaned_workdirs()
        self._context = process_context or multiprocessing.get_context("spawn")
        self._timeout_seconds = timeout_seconds
        self._jobs: dict[str, _LocalJob] = {}
        self._lock = Lock()
        self._replacement_lock = Lock()
        self._housekeeping_stop = Event()
        self._housekeeping_thread: Thread | None = Thread(
            target=self._housekeeping_loop,
            name="dvs-validation-housekeeping",
            daemon=True,
        )
        try:
            self._housekeeping_thread.start()
        except RuntimeError:
            self._housekeeping_thread = None
            _LOGGER.exception("Could not start local validation housekeeping")

    def _housekeeping_loop(self) -> None:
        while not self._housekeeping_stop.wait(_HOUSEKEEPING_INTERVAL_SECONDS):
            try:
                with self._lock:
                    self._purge_expired(monotonic())
            except Exception:
                _LOGGER.exception("Local validation housekeeping failed")

    def _close_job_resources(self, job: _LocalJob) -> None:
        connection = job.connection
        if connection is not None:
            try:
                connection.close()
            except Exception:
                _LOGGER.debug("Validation result connection was already closed")
            job.connection = None
        process = job.process
        if process is not None:
            try:
                stopped = not process.is_alive()
            except Exception:
                _LOGGER.debug("Could not inspect validation worker process handle", exc_info=True)
                stopped = False
            if stopped:
                try:
                    process.join(timeout=0)
                    process.close()
                except Exception:
                    _LOGGER.debug("Validation worker process handle was already closed")
                finally:
                    job.process = None

    def validate_request(self, request: BasicValidationRequest) -> None:
        """Validate uploaded content before the web adapter clears its controls."""
        validate_basic_request(request)

    def find_operation(self, owner_id: str, operation_id: str) -> str | None:
        """Return the owner's job for a previously accepted request token."""
        with self._lock:
            self._purge_expired(monotonic())
            return next(
                (
                    job_id
                    for job_id, job in self._jobs.items()
                    if job.owner_id == owner_id and job.operation_id == operation_id
                ),
                None,
            )

    def _purge_expired(self, now: float) -> set[str]:
        timeout_stop_failures: set[str] = set()
        for job_id, job in self._jobs.items():
            if (
                job.result is None
                and now - job.submitted_at >= self._timeout_seconds
            ):
                process = job.process
                if process is not None and not _stop_process(process):
                    if not job.timeout_stop_failed:
                        _LOGGER.error("Timed-out validation worker could not be stopped")
                        job.timeout_stop_failed = True
                    timeout_stop_failures.add(job_id)
                    continue
                self._remove_job_directory(job)
                self._close_job_resources(job)
                job.result = _TIMEOUT_ERROR
                job.expires_at = now + _RESULT_TTL_SECONDS

        expired = [
            job_id
            for job_id, job in self._jobs.items()
            if job.expires_at is not None and job.expires_at <= now
        ]
        for job_id in expired:
            job = self._jobs[job_id]
            if job.process is not None and not _stop_process(job.process):
                if not job.timeout_stop_failed:
                    _LOGGER.error("Expired validation worker could not be stopped")
                    job.timeout_stop_failed = True
                timeout_stop_failures.add(job_id)
                continue
            self._jobs.pop(job_id)
            self._remove_job_directory(job)
            self._close_job_resources(job)
        return timeout_stop_failures

    def _remove_job_directory(self, job: _LocalJob) -> None:
        working_directory = job.working_directory
        if _remove_working_directory(working_directory):
            job.working_directory = None

    def _retain_result(
        self,
        job: _LocalJob,
        result: BasicValidationResult | BasicValidationJobError,
    ) -> None:
        process = job.process
        if process is not None:
            try:
                if process.is_alive():
                    process.join(timeout=2)
            except Exception:
                _LOGGER.debug("Validation worker could not be joined after returning a result", exc_info=True)
        self._remove_job_directory(job)
        job.result = result
        job.expires_at = monotonic() + _RESULT_TTL_SECONDS
        self._close_job_resources(job)

    def _collect_result(self, job: _LocalJob) -> bool:
        connection = job.connection
        process = job.process
        try:
            while connection is not None and connection.poll():
                message = connection.recv()
                if isinstance(message, BasicValidationProgress):
                    job.stage = message.stage
                    continue
                self._retain_result(
                    job,
                    message if isinstance(message, (BasicValidationResult, BasicValidationJobError)) else _SERVICE_ERROR,
                )
                return True
        except Exception:
            if process is not None and not _stop_process(process):
                raise RuntimeError("A failed validation worker could not be stopped safely.")
            self._retain_result(job, _SERVICE_ERROR)
            return True

        try:
            process_stopped = process is not None and not process.is_alive()
        except Exception:
            process_stopped = process is not None and _stop_process(process)
            _LOGGER.warning("Could not inspect local validation worker; reporting a service error")
            if not process_stopped:
                raise RuntimeError("A failed validation worker could not be stopped safely.")
        if process_stopped:
            try:
                process.join()
            except Exception:
                _LOGGER.debug("Validation worker could not be joined", exc_info=True)
            self._retain_result(job, _SERVICE_ERROR)
            return True
        return False

    def _start_process(
        self,
        job_id: str,
        request: BasicValidationRequest,
        working_directory: str,
        result_sender: Connection,
    ) -> None:
        process = None
        try:
            with self._lock:
                job = self._jobs.get(job_id)
                cancelled_before_start = job is None or job.cancel_requested.is_set()
            if cancelled_before_start:
                try:
                    result_sender.close()
                except Exception:
                    pass
                _remove_working_directory(working_directory)
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        job.starter = None
                        job.start_event.set()
                        job.working_directory = None
                return

            staged_request = _stage_local_request(request, working_directory)
            with self._lock:
                job = self._jobs.get(job_id)
                cancelled_before_start = job is None or job.cancel_requested.is_set()
            if cancelled_before_start:
                try:
                    result_sender.close()
                except Exception:
                    pass
                _remove_working_directory(working_directory)
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job is not None:
                        job.starter = None
                        job.start_event.set()
                        job.working_directory = None
                return

            process = self._context.Process(
                target=_run_validation_process,
                args=(staged_request, working_directory, result_sender),
                daemon=True,
            )
            process.start()
        except Exception:
            stopped = process is None or _stop_process(process)
            try:
                result_sender.close()
            except Exception:
                pass
            _LOGGER.warning("Could not start local validation worker")
            with self._lock:
                job = self._jobs.get(job_id)
                if job is not None:
                    job.start_event.set()
                    job.starter = None
                    if process is not None:
                        job.process = process
                    if stopped:
                        self._remove_job_directory(job)
                        self._close_job_resources(job)
                        if job.result is None:
                            job.result = _SERVICE_ERROR
                            job.expires_at = monotonic() + _RESULT_TTL_SECONDS
                    else:
                        # Startup may raise after the child has actually launched.
                        # Keep it attached so polling, timeout and cancellation can
                        # continue to account for and stop it safely.
                        _LOGGER.error("Validation worker may still be running after startup failure")
                else:
                    if stopped:
                        _remove_working_directory(working_directory)
                        if process is not None:
                            try:
                                process.close()
                            except Exception:
                                _LOGGER.debug("Validation worker handle was already closed")
                    elif process is not None:
                        _LOGGER.error("Validation worker may still be running after startup failure")
            return

        try:
            result_sender.close()
        except (OSError, ValueError):
            _LOGGER.debug("Validation result sender was already closed")
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                cancelled = True
            else:
                job.process = process
                job.starter = None
                job.start_event.set()
                cancelled = (
                    isinstance(job.result, BasicValidationJobError)
                    and job.result.code == "cancelled"
                )
                completed = job.result is not None

        if job is None or cancelled or completed:
            if _stop_process(process):
                _remove_working_directory(working_directory)
                try:
                    process.close()
                except (AssertionError, OSError, ValueError):
                    _LOGGER.debug("Cancelled validation worker handle was already closed")

    def _active(self, job: _LocalJob) -> bool:
        return (
            job.result is None
            or _job_has_running_process(job)
            or (job.starter is not None and job.starter.is_alive())
        )

    def _submit_locked(
        self,
        owner_id: str,
        request: BasicValidationRequest,
        *,
        operation_id: str | None = None,
    ) -> str:
        owner_job = next(
            (
                job for job in self._jobs.values()
                if job.owner_id == owner_id and self._active(job)
            ),
            None,
        )
        if owner_job is not None:
            raise BasicValidationBusyError(
                "This user's previous validation is still stopping.",
                active_job_id=owner_job.job_id,
            )
        active = sum(self._active(job) for job in self._jobs.values())
        if active >= _MAX_OUTSTANDING_JOBS:
            raise BasicValidationBusyError("The local validation capacity is full.")

        job_id = uuid4().hex
        working_directory = tempfile.mkdtemp(prefix=f"dvs-validation-{job_id[:8]}-")
        try:
            (Path(working_directory) / _OWNER_PID_FILENAME).write_text(
                str(os.getpid()), encoding="ascii"
            )
        except OSError:
            _remove_working_directory(working_directory)
            raise
        try:
            result_receiver, result_sender = self._context.Pipe(duplex=False)
        except Exception:
            _remove_working_directory(working_directory)
            raise
        job = _LocalJob(
            job_id=job_id,
            owner_id=owner_id,
            operation_id=operation_id,
            connection=result_receiver,
            working_directory=working_directory,
        )
        starter = Thread(
            target=self._start_process,
            args=(job_id, request, working_directory, result_sender),
            name=f"dvs-validation-start-{job_id[:8]}",
            daemon=True,
        )
        job.starter = starter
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

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str:
        """Submit only when the owner has no running job (low-level port operation)."""
        with self._lock:
            self._purge_expired(monotonic())
            return self._submit_locked(owner_id, request)

    def replace(
        self,
        owner_id: str,
        request: BasicValidationRequest,
        operation_id: str | None = None,
    ) -> str:
        """Cancel the owner's active job safely before starting its replacement."""
        with self._replacement_lock:
            starters: list[tuple[_LocalJob, Thread]] = []
            with self._lock:
                self._purge_expired(monotonic())
                if operation_id is not None:
                    existing_job_id = next(
                        (
                            job_id
                            for job_id, job in self._jobs.items()
                            if job.owner_id == owner_id and job.operation_id == operation_id
                        ),
                        None,
                    )
                    if existing_job_id is not None:
                        return existing_job_id
                owner_jobs = [
                    job for job in self._jobs.values()
                    if job.owner_id == owner_id and self._active(job)
                ]
                for job in owner_jobs:
                    if self._collect_result(job):
                        # A worker can publish its final result just before its
                        # process exits. Do not leave that completed process
                        # holding the owner's slot until result expiry.
                        process = job.process
                        if process is not None and not _stop_process(process):
                            raise BasicValidationBusyError(
                                "Your previous validation is still stopping. Try again shortly.",
                                active_job_id=job.job_id,
                            )
                        self._close_job_resources(job)
                        continue
                    process = job.process
                    if process is not None and not _stop_process(process):
                        raise BasicValidationBusyError(
                            "Your previous validation could not be stopped yet. Try again shortly.",
                            active_job_id=job.job_id,
                        )
                    starter = job.starter
                    starter_is_running = starter is not None and starter.is_alive()
                    if starter_is_running:
                        job.cancel_requested.set()
                    else:
                        self._remove_job_directory(job)
                        self._close_job_resources(job)
                    job.result = BasicValidationJobError(
                        "cancelled",
                        "A new validation was started, so this validation was cancelled.",
                    )
                    job.expires_at = monotonic() + _RESULT_TTL_SECONDS
                    if starter_is_running:
                        starters.append((job, starter))

            # A starter may still be between Process.start() and attaching its
            # process handle. Let it observe the cancelled state and stop that
            # process before reserving capacity for the replacement.
            for job, starter in starters:
                starter.join(timeout=4)
                if starter.is_alive():
                    raise BasicValidationBusyError(
                        "Your previous validation is still stopping. Try again shortly.",
                        active_job_id=job.job_id,
                    )
                with self._lock:
                    process = job.process
                    if process is not None and not _stop_process(process):
                        raise BasicValidationBusyError(
                            "Your previous validation could not be stopped yet. Try again shortly.",
                            active_job_id=job.job_id,
                        )
                    self._remove_job_directory(job)
                    self._close_job_resources(job)

            with self._lock:
                self._purge_expired(monotonic())
                if operation_id is not None:
                    existing_job_id = next(
                        (
                            job_id
                            for job_id, job in self._jobs.items()
                            if job.owner_id == owner_id and job.operation_id == operation_id
                        ),
                        None,
                    )
                    if existing_job_id is not None:
                        return existing_job_id
                return self._submit_locked(owner_id, request, operation_id=operation_id)

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll:
        with self._lock:
            now = monotonic()
            timeout_stop_failures = self._purge_expired(now)
            job = self._jobs.get(job_id)
            if job is None or job.owner_id != owner_id:
                return BasicValidationPoll(
                    complete=True,
                    error=BasicValidationJobError(
                        "service_error",
                        "We could not find this validation. Upload your workbooks and try again.",
                    ),
                )
            if job_id in timeout_stop_failures:
                raise RuntimeError("A timed-out validation worker could not be stopped safely.")
            if job.result is not None:
                result = job.result
                if isinstance(result, BasicValidationJobError):
                    return BasicValidationPoll(complete=True, error=result, stage=job.stage)
                return BasicValidationPoll(complete=True, result=result, stage=job.stage)
            if self._collect_result(job):
                result = job.result
                if isinstance(result, BasicValidationJobError):
                    return BasicValidationPoll(complete=True, error=result, stage=job.stage)
                return BasicValidationPoll(complete=True, result=result, stage=job.stage)
            return BasicValidationPoll(complete=False, stage=job.stage)

    def cancel(self, owner_id: str, job_id: str) -> bool:
        """Stop an active owner's isolated process and remove its temporary files."""
        with self._lock:
            now = monotonic()
            self._purge_expired(now)
            job = self._jobs.get(job_id)
            if job is None or job.owner_id != owner_id:
                return False
            if job.result is not None:
                return (
                    isinstance(job.result, BasicValidationJobError)
                    and job.result.code == "cancelled"
                )
            if self._collect_result(job):
                return False

            process = job.process
            if process is not None and not _stop_process(process):
                return False
            self._remove_job_directory(job)
            self._close_job_resources(job)
            job.result = BasicValidationJobError(
                "cancelled",
                "Validation was cancelled. Upload your workbook again to start a new validation.",
            )
            job.expires_at = monotonic() + _RESULT_TTL_SECONDS
            return True

    def shutdown(self) -> None:
        """Stop local validation workers and clean their scratch directories."""
        self._housekeeping_stop.set()
        housekeeping_thread = self._housekeeping_thread
        if housekeeping_thread is not None and housekeeping_thread is not current_thread():
            housekeeping_thread.join(timeout=2)
        starters = []
        with self._lock:
            for job in self._jobs.values():
                starter = job.starter
                if starter is not None:
                    starters.append(starter)
                process = job.process
                if process is not None:
                    _stop_process(process)
                elif job.result is None:
                    job.result = BasicValidationJobError(
                        "cancelled",
                        "Validation was cancelled because the local service stopped.",
                    )
                working_directory = job.working_directory
                if working_directory:
                    self._remove_job_directory(job)
                self._close_job_resources(job)
            self._jobs.clear()
        for starter in starters:
            starter.join(timeout=2)
