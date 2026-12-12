"""Azure Storage Queue worker for the hosted validation adapter.

Run with ``python -m services.validation_worker`` in the worker container.
Local development does not start or import this process.
"""

from __future__ import annotations

import base64
import json
import logging
import multiprocessing
import shutil
import tempfile
import time
from threading import Event, Lock, Thread

from application.basic_validation_models import BasicValidationRequest
from services.azure_basic_validation_jobs import AzureBasicValidationJobs, _MESSAGE_VERSION, _SERVICE_ERROR
from services.basic_validation import BasicValidationInputError, validate_basic_workbooks

_LOGGER = logging.getLogger(__name__)
_MAX_DEQUEUE_COUNT = 5
_VISIBILITY_TIMEOUT = 3600
_RESULT_TTL_SECONDS = 600
_HEARTBEAT_SECONDS = 300


def _validate_in_child(request: BasicValidationRequest, working_directory: str, sender) -> None:
    """Run DataPrepKit in a killable, single-job child process."""
    try:
        def report_progress(stage):
            sender.send(("progress", stage))

        sender.send(("result", validate_basic_workbooks(
            request,
            working_directory=working_directory,
            progress_callback=report_progress,
        )))
    except BasicValidationInputError as exc:
        sender.send(("input_error", str(exc), exc.field))
    except Exception:
        sender.send(("service_error", _SERVICE_ERROR.message, None))
    finally:
        sender.close()


class AzureValidationWorker:
    """Idempotent queue consumer; SQL job state is authoritative across retries."""

    def __init__(self, jobs: AzureBasicValidationJobs):
        self._jobs = jobs
        self._engine = jobs._engine
        self._container = jobs._container
        self._queue = jobs._queue
        self._next_expiry_sweep = 0.0

    def run_once(self) -> bool:
        from sqlalchemy import text

        if time.monotonic() >= self._next_expiry_sweep:
            self._jobs.purge_expired()
            self._next_expiry_sweep = time.monotonic() + 60
        # Recover an accepted SQL outbox entry if the web process died before sending.
        self._jobs._dispatch_outbox()
        message = self._queue.receive_message(visibility_timeout=_VISIBILITY_TIMEOUT)
        if message is None:
            return False
        terminal = False
        payload = None
        job_id = None
        heartbeat_stop = Event()
        heartbeat_thread = None
        message_ref = [message]
        message_lock = Lock()
        try:
            payload = json.loads(message.content)
            if (payload.get("message_type") != "validation.requested"
                    or payload.get("schema_version") != _MESSAGE_VERSION
                    or not isinstance(payload.get("job_id"), str)
                    or len(payload["job_id"]) != 32
                    or payload.get("message_id") != payload.get("job_id")):
                raise ValueError("Unsupported validation queue message.")
            job_id = payload["job_id"]
            with self._engine.begin() as connection:
                row = connection.execute(text(
                    "SELECT owner_id,status,candidate_blob,template_blob,candidate_filename,"
                    "template_filename,selected_checks FROM dbo.validation_jobs WITH (UPDLOCK,ROWLOCK) "
                    "WHERE job_id=:job"
                ), {"job": job_id}).first()
                if row is None or row.status in {"complete", "failed", "cancelled"}:
                    self._queue.delete_message(message)
                    terminal = True
                    return True
                # A worker killed after claiming a row can be retried after the message
                # visibility timeout. Long-running claims are not stolen prematurely.
                claim = connection.execute(text(
                    "UPDATE dbo.validation_jobs SET status='running',progress_stage='checking_workbooks',updated_at=SYSUTCDATETIME() "
                    "WHERE job_id=:job AND (status='queued' OR "
                    "(status='running' AND updated_at<DATEADD(hour,-1,SYSUTCDATETIME())))"
                ), {"job": job_id})
                if claim.rowcount != 1:
                    self._queue.delete_message(message)
                    return True

            heartbeat_thread = Thread(
                target=self._keep_lease,
                args=(job_id, message_ref, message_lock, heartbeat_stop),
                name=f"validation-lease-{job_id[:8]}",
                daemon=True,
            )
            heartbeat_thread.start()

            candidate = self._container.download_blob(row.candidate_blob).readall()
            template = self._container.download_blob(row.template_blob).readall()
            request = BasicValidationRequest(
                candidate_contents="data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(candidate).decode("ascii"),
                candidate_filename=row.candidate_filename,
                template_contents="data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(template).decode("ascii"),
                template_filename=row.template_filename,
                selected_checks=tuple(json.loads(row.selected_checks)),
            )
            outcome = self._validate_with_cancellation(job_id, request)
            if outcome[0] == "cancelled":
                heartbeat_stop.set()
                heartbeat_thread.join(timeout=5)
                with message_lock:
                    message = message_ref[0]
                self._queue.delete_message(message)
                terminal = True
                return True
            if outcome[0] == "input_error":
                raise BasicValidationInputError(outcome[1], outcome[2] or "candidate_upload")
            if outcome[0] != "result":
                raise RuntimeError("The validation worker could not complete the workbook checks.")
            result = outcome[1]
            encoded_result = json.dumps(result.to_dict(), ensure_ascii=True, separators=(",", ":"))
            with self._engine.begin() as connection:
                connection.execute(text(
                    "UPDATE dbo.validation_jobs SET status='complete',result_json=:result,"
                    "updated_at=SYSUTCDATETIME(),expires_at=DATEADD(second,:ttl,SYSUTCDATETIME()) "
                    "WHERE job_id=:job AND status='running'"
                ), {"result": encoded_result, "job": job_id, "ttl": _RESULT_TTL_SECONDS})
            heartbeat_stop.set()
            heartbeat_thread.join(timeout=5)
            with message_lock:
                message = message_ref[0]
            self._queue.delete_message(message)
            terminal = True
            return True
        except BasicValidationInputError as exc:
            if heartbeat_thread is not None:
                heartbeat_stop.set()
                heartbeat_thread.join(timeout=5)
                with message_lock:
                    message = message_ref[0]
            if isinstance(job_id, str):
                with self._engine.begin() as connection:
                    connection.execute(text(
                        "UPDATE dbo.validation_jobs SET status='failed',error_code='input_error',"
                        "error_message=:message,updated_at=SYSUTCDATETIME(),"
                        "expires_at=DATEADD(second,:ttl,SYSUTCDATETIME()) WHERE job_id=:job AND status='running'"
                    ), {"message": str(exc)[:500], "job": job_id, "ttl": _RESULT_TTL_SECONDS})
            self._queue.delete_message(message)
            terminal = True
            return True
        except Exception as exc:
            _LOGGER.error("Validation queue message failed", extra={"error_type": type(exc).__name__})
            if heartbeat_thread is not None:
                heartbeat_stop.set()
                heartbeat_thread.join(timeout=5)
                with message_lock:
                    message = message_ref[0]
            if message.dequeue_count >= _MAX_DEQUEUE_COUNT and isinstance(job_id, str):
                with self._engine.begin() as connection:
                    connection.execute(text(
                        "UPDATE dbo.validation_jobs SET status='failed',error_code='service_error',"
                        "error_message=:message,updated_at=SYSUTCDATETIME(),"
                        "expires_at=DATEADD(second,:ttl,SYSUTCDATETIME()) WHERE job_id=:job "
                        "AND status IN ('queued','running')"
                    ), {"message": _SERVICE_ERROR.message, "job": job_id, "ttl": _RESULT_TTL_SECONDS})
                self._delete_job_blobs(job_id)
                self._queue.delete_message(message)
                terminal = True
                return True
            if message.dequeue_count >= _MAX_DEQUEUE_COUNT:
                # Poison or unsupported schema: discard after bounded retries.
                self._queue.delete_message(message)
                terminal = True
                return True
            # This worker claimed the job, so make it available for the next
            # delivery instead of leaving it in 'running' until stale-lease expiry.
            if isinstance(job_id, str):
                with self._engine.begin() as connection:
                    connection.execute(text(
                        "UPDATE dbo.validation_jobs SET status='queued',progress_stage='checking_workbooks',updated_at=SYSUTCDATETIME() "
                        "WHERE job_id=:job AND status='running'"
                    ), {"job": job_id})
            # Leave the message in the queue. It will become visible after a short delay.
            self._queue.update_message(message, visibility_timeout=30)
            return False
        finally:
            if heartbeat_thread is not None:
                heartbeat_stop.set()
                heartbeat_thread.join(timeout=5)
                with message_lock:
                    message = message_ref[0]
            if terminal and isinstance(job_id, str):
                self._delete_job_blobs(job_id)

    def _validate_with_cancellation(self, job_id: str, request: BasicValidationRequest):
        """Run one bounded child and terminate it if the owner cancels remotely."""
        from sqlalchemy import text
        context = multiprocessing.get_context("spawn")
        receiver, sender = context.Pipe(duplex=False)
        working_directory = tempfile.mkdtemp(prefix="dvs-hosted-validation-")
        process = context.Process(
            target=_validate_in_child,
            args=(request, working_directory, sender),
            daemon=True,
            name=f"dvs-validation-{job_id[:8]}",
        )
        try:
            process.start()
            sender.close()
            outcome = None
            while process.is_alive() or receiver.poll():
                if receiver.poll(0.5):
                    message = receiver.recv()
                    if isinstance(message, tuple) and message and message[0] == "progress":
                        stage = message[1]
                        if stage not in {"checking_workbooks", "running_checks"}:
                            continue
                        with self._engine.begin() as connection:
                            connection.execute(text(
                                "UPDATE dbo.validation_jobs SET progress_stage=:stage,updated_at=SYSUTCDATETIME() "
                                "WHERE job_id=:job AND status='running'"
                            ), {"stage": stage, "job": job_id})
                        continue
                    outcome = message
                    continue
                if not process.is_alive():
                    break
                with self._engine.connect() as connection:
                    status = connection.execute(text(
                        "SELECT status FROM dbo.validation_jobs WHERE job_id=:job"
                    ), {"job": job_id}).scalar_one_or_none()
                if status != "running":
                    process.terminate()
                    process.join(timeout=3)
                    if process.is_alive():
                        process.kill()
                        process.join(timeout=3)
                    return ("cancelled",)
            process.join(timeout=1)
            while receiver.poll():
                message = receiver.recv()
                if isinstance(message, tuple) and message and message[0] != "progress":
                    outcome = message
            return outcome or ("service_error", _SERVICE_ERROR.message, None)
        finally:
            if process.is_alive():
                process.terminate()
                process.join(timeout=3)
                if process.is_alive():
                    process.kill()
                    process.join(timeout=3)
            receiver.close()
            sender.close()
            shutil.rmtree(working_directory, ignore_errors=True)

    def _keep_lease(self, job_id: str, message_ref: list, message_lock: Lock, stop: Event) -> None:
        """Extend the queue lease and SQL running lease while Pandas is working."""
        from sqlalchemy import text
        while not stop.wait(_HEARTBEAT_SECONDS):
            try:
                with message_lock:
                    current_message = message_ref[0]
                updated_message = self._queue.update_message(
                    current_message, visibility_timeout=_VISIBILITY_TIMEOUT
                )
                with message_lock:
                    message_ref[0] = updated_message
                with self._engine.begin() as connection:
                    connection.execute(text(
                        "UPDATE dbo.validation_jobs SET updated_at=SYSUTCDATETIME() "
                        "WHERE job_id=:job AND status='running'"
                    ), {"job": job_id})
            except Exception as exc:
                _LOGGER.warning(
                    "Could not extend validation worker lease",
                    extra={"job_id": job_id, "error_type": type(exc).__name__},
                )

    def _delete_job_blobs(self, job_id: str) -> None:
        from sqlalchemy import text
        with self._engine.connect() as connection:
            row = connection.execute(text(
                "SELECT candidate_blob,template_blob FROM dbo.validation_jobs WHERE job_id=:job"
            ), {"job": job_id}).first()
        if row:
            self._jobs._delete_blob(row.candidate_blob)
            self._jobs._delete_blob(row.template_blob)

    def run_forever(self, *, idle_sleep_seconds: float = 2.0) -> None:
        while True:
            try:
                processed = self.run_once()
            except Exception as exc:
                _LOGGER.error("Validation worker loop failed", extra={"error_type": type(exc).__name__})
                time.sleep(5)
                continue
            if not processed:
                time.sleep(idle_sleep_seconds)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    _cleanup_orphaned_workdirs()
    AzureValidationWorker(AzureBasicValidationJobs.from_environment()).run_forever()


def _cleanup_orphaned_workdirs(*, max_age_seconds: int = 3600) -> None:
    """Remove crash leftovers only from this worker's uniquely named temp folders."""
    import os
    root = tempfile.gettempdir()
    now = time.time()
    for name in os.listdir(root):
        if not name.startswith("dvs-hosted-validation-"):
            continue
        path = os.path.join(root, name)
        try:
            if os.path.isdir(path) and now - os.stat(path).st_mtime > max_age_seconds:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            _LOGGER.warning("Could not clean an expired worker temporary directory")


if __name__ == "__main__":
    main()
