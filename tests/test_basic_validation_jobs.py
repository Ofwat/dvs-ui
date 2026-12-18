from pathlib import Path
from threading import Barrier, Event
from time import monotonic, sleep
from concurrent.futures import ThreadPoolExecutor
import os
import tempfile
import unittest
from unittest.mock import patch

from application.basic_validation import BasicValidationApplication
from application.basic_validation_models import (
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationJobError,
    BasicValidationPoll,
    BasicValidationProgress,
    BasicValidationRequest,
    BasicValidationResult,
    RUNNING_CHECKS,
)
from services import local_basic_validation_jobs as local_jobs_module
from services.local_basic_validation_jobs import (
    LocalBasicValidationJobs,
    _cleanup_orphaned_workdirs,
    _stop_process,
)
from services.validation_tempdirs import OWNER_PID_FILENAME


class FakePipe:
    def __init__(self):
        self.payload = None
        self.closed = False


class FakeConnection:
    def __init__(self, pipe: FakePipe, *, receiving: bool):
        self.pipe = pipe
        self.receiving = receiving

    def send(self, payload):
        self.pipe.payload = payload

    def poll(self, timeout=0):
        return self.pipe.payload is not None

    def recv(self):
        payload = self.pipe.payload
        self.pipe.payload = None
        return payload

    def close(self):
        if self.receiving:
            self.pipe.closed = True


class FakeProcess:
    def __init__(self, *, target, args, daemon, start_gate=None, start_entered=None):
        self.target = target
        self.args = args
        self.daemon = daemon
        self.alive = False
        self.terminated = False
        self.closed = False
        self.start_gate = start_gate
        self.start_entered = start_entered

    def start(self):
        if self.start_entered is not None:
            self.start_entered.set()
        if self.start_gate is not None:
            self.start_gate.wait(timeout=3)
        self.alive = True

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.terminated = True
        self.alive = False

    def kill(self):
        self.terminate()

    def join(self, timeout=None):
        return None

    def close(self):
        self.closed = True


class FakeProcessContext:
    def __init__(self, *, start_gate=None):
        self.processes = []
        self.pipes = []
        self.start_gate = start_gate
        self.start_entered = Event() if start_gate is not None else None

    def Pipe(self, duplex=False):
        pipe = FakePipe()
        self.pipes.append(pipe)
        return (
            FakeConnection(pipe, receiving=True),
            FakeConnection(pipe, receiving=False),
        )

    def Process(self, *, target, args, daemon):
        process = FakeProcess(
            target=target,
            args=args,
            daemon=daemon,
            start_gate=self.start_gate,
            start_entered=self.start_entered,
        )
        self.processes.append(process)
        return process


class LocalBasicValidationJobTests(unittest.TestCase):
    def setUp(self):
        self.adapters = []

    def tearDown(self):
        for adapter in self.adapters:
            adapter.shutdown()

    def create_jobs(self, context):
        adapter = LocalBasicValidationJobs(process_context=context)
        self.adapters.append(adapter)
        return adapter

    def wait_for_start(self, adapter, job_id):
        self.assertTrue(adapter._jobs[job_id].start_event.wait(timeout=2))

    def test_startup_cleanup_removes_abandoned_standalone_workbooks_and_keeps_live_work(self):
        with tempfile.TemporaryDirectory() as root:
            abandoned = Path(root) / "dvs-basic-validation-abandoned"
            abandoned.mkdir()
            (abandoned / "candidate.xlsx").write_bytes(b"stale")
            os.utime(abandoned, (1, 1))

            active = Path(root) / "dvs-validation-active"
            active.mkdir()
            (active / OWNER_PID_FILENAME).write_text(str(os.getpid()), encoding="ascii")

            _cleanup_orphaned_workdirs(root)

            self.assertFalse(abandoned.exists())
            self.assertTrue(active.exists())

    def test_worker_shutdown_falls_back_to_kill_when_terminate_races(self):
        class TerminateRaceProcess:
            alive = True
            killed = False

            def is_alive(self):
                return self.alive

            def terminate(self):
                raise OSError("worker exited during terminate")

            def kill(self):
                self.killed = True
                self.alive = False

            def join(self, timeout=None):
                return None

        process = TerminateRaceProcess()

        self.assertTrue(_stop_process(process))
        self.assertTrue(process.killed)

    def test_application_cancel_delegates_to_job_api(self):
        class JobsSpy:
            submitted = False
            cancelled = False

            def validate_request(self, request):
                return None

            def submit(self, owner_id, request):
                self.submitted = True
                return "job-id"

            def replace(self, owner_id, request):
                return self.submit(owner_id, request)

            def poll(self, owner_id, job_id):
                return BasicValidationPoll(complete=False)

            def cancel(self, owner_id, job_id):
                self.cancelled = owner_id == "browser:alice" and job_id == "job-id"
                return self.cancelled

        jobs = JobsSpy()
        api = BasicValidationApplication(jobs)
        self.assertTrue(api.cancel("browser:alice", "job-id"))
        self.assertTrue(jobs.cancelled)

    def test_application_rejects_invalid_input_before_job_handover(self):
        class JobsSpy:
            submitted = False

            def validate_request(self, request):
                from services.basic_validation import validate_basic_request

                validate_basic_request(request)

            def submit(self, owner_id, request):
                self.submitted = True
                return "job-id"

            def replace(self, owner_id, request):
                return self.submit(owner_id, request)

            def poll(self, owner_id, job_id):
                return BasicValidationPoll(complete=False)

            def cancel(self, owner_id, job_id):
                return False

        jobs = JobsSpy()
        api = BasicValidationApplication(jobs)
        with self.assertRaises(BasicValidationInputError) as error:
            api.start("browser:alice", BasicValidationRequest(None, None, None, None, ()))

        self.assertEqual(error.exception.field, "candidate_upload")
        self.assertFalse(jobs.submitted)

    def test_job_can_only_be_polled_and_cancelled_by_its_owner(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        request = BasicValidationRequest(None, None, None, None, ())

        job_id = jobs.submit("browser:alice", request)
        self.wait_for_start(jobs, job_id)
        process = context.processes[0]
        poll = jobs.poll("browser:bob", job_id)

        self.assertTrue(poll.complete)
        self.assertEqual(poll.error.code, "service_error")
        self.assertFalse(jobs.cancel("browser:bob", job_id))
        self.assertFalse(process.terminated)
        self.assertFalse(jobs.poll("browser:alice", job_id).complete)
        with self.assertRaises(BasicValidationBusyError) as busy:
            jobs.submit("browser:alice", request)
        self.assertEqual(busy.exception.active_job_id, job_id)
        jobs.submit("browser:bob", request)
        with self.assertRaises(BasicValidationBusyError):
            jobs.submit("browser:carol", request)

    def test_replacement_cancels_previous_owner_job_before_starting_new_one(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        request = BasicValidationRequest(None, None, None, None, ())
        previous_id = jobs.replace("browser:alice", request)
        self.wait_for_start(jobs, previous_id)
        previous_process = context.processes[0]

        replacement_id = jobs.replace("browser:alice", request)
        self.wait_for_start(jobs, replacement_id)

        self.assertNotEqual(previous_id, replacement_id)
        self.assertTrue(previous_process.terminated)
        previous_poll = jobs.poll("browser:alice", previous_id)
        self.assertTrue(previous_poll.complete)
        self.assertEqual(previous_poll.error.code, "cancelled")
        self.assertFalse(jobs.poll("browser:alice", replacement_id).complete)
        self.assertEqual(
            sum(job.owner_id == "browser:alice" and jobs._active(job) for job in jobs._jobs.values()),
            1,
        )

    def test_replacement_reaps_worker_that_sent_result_before_exiting(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        request = BasicValidationRequest(None, None, None, None, ())

        previous_id = jobs.submit("browser:alice", request)
        self.wait_for_start(jobs, previous_id)
        previous_process = context.processes[0]
        jobs._jobs[previous_id].connection.pipe.payload = BasicValidationJobError(
            "service_error", "The worker completed with an error."
        )

        replacement_id = jobs.replace("browser:alice", request)

        self.assertNotEqual(replacement_id, previous_id)
        self.assertTrue(previous_process.terminated)
        self.wait_for_start(jobs, replacement_id)
        self.assertFalse(jobs.poll("browser:alice", replacement_id).complete)

    def test_local_worker_receives_paths_instead_of_large_workbook_payloads(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        prefix = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,"
        candidate = prefix + "A" * 100_000
        template = prefix + "B" * 100_000
        request = BasicValidationRequest(
            candidate, "candidate.xlsx", template, "template.xlsx", ("formula_error",)
        )

        job_id = jobs.submit("browser:alice", request)
        self.wait_for_start(jobs, job_id)

        staged = context.processes[0].args[0]
        self.assertIsInstance(staged, local_jobs_module._StagedLocalRequest)
        self.assertIsNone(staged.candidate_contents)
        self.assertIsNone(staged.template_contents)
        self.assertEqual(Path(staged.candidate_contents_path).read_text(encoding="utf-8"), candidate)
        self.assertEqual(Path(staged.template_contents_path).read_text(encoding="utf-8"), template)

        restored = local_jobs_module._restore_local_request(staged)

        self.assertEqual(restored, request)
        self.assertFalse(Path(staged.candidate_contents_path).exists())
        self.assertFalse(Path(staged.template_contents_path).exists())
        self.assertTrue(jobs.cancel("browser:alice", job_id))

    def test_repeated_operation_id_returns_same_job_without_replacing_worker(self):
        start_gate = Event()
        context = FakeProcessContext(start_gate=start_gate)
        jobs = self.create_jobs(context)
        request = BasicValidationRequest(None, None, None, None, ())

        first_id = jobs.replace("browser:alice", request, operation_id="a" * 32)
        self.assertTrue(context.start_entered.wait(timeout=1))
        repeated_id = jobs.replace("browser:alice", request, operation_id="a" * 32)
        start_gate.set()

        self.assertEqual(repeated_id, first_id)
        self.assertEqual(len(context.processes), 1)
        self.assertFalse(context.processes[0].terminated)
        self.assertFalse(jobs.poll("browser:alice", first_id).complete)

    def test_simultaneous_retries_with_same_operation_id_create_one_job(self):
        start_gate = Event()
        context = FakeProcessContext(start_gate=start_gate)
        jobs = self.create_jobs(context)
        request = BasicValidationRequest(None, None, None, None, ())
        operation_id = "d" * 32
        barrier = Barrier(16)

        def retry_once():
            barrier.wait(timeout=2)
            return jobs.replace("browser:alice", request, operation_id=operation_id)

        with ThreadPoolExecutor(max_workers=16) as pool:
            job_ids = list(pool.map(lambda _index: retry_once(), range(16)))

        start_gate.set()
        self.assertEqual(len(set(job_ids)), 1)
        self.assertEqual(len(context.processes), 1)
        self.wait_for_start(jobs, job_ids[0])
        self.assertFalse(jobs.poll("browser:alice", job_ids[0]).complete)

    def test_replacement_is_serialized_for_simultaneous_same_owner_starts(self):
        jobs = self.create_jobs(FakeProcessContext())
        request = BasicValidationRequest(None, None, None, None, ())
        barrier = Barrier(2)

        def replace_once():
            barrier.wait(timeout=2)
            return jobs.replace("browser:alice", request)

        with ThreadPoolExecutor(max_workers=2) as pool:
            job_ids = list(pool.map(lambda _index: replace_once(), range(2)))

        self.assertEqual(len(set(job_ids)), 2)
        active = [job for job in jobs._jobs.values() if job.owner_id == "browser:alice" and jobs._active(job)]
        self.assertEqual(len(active), 1)
        self.assertEqual(sum(job.result is not None for job in jobs._jobs.values()), 1)

    def test_simultaneous_same_owner_submissions_create_only_one_job(self):
        jobs = self.create_jobs(FakeProcessContext())
        request = BasicValidationRequest(None, None, None, None, ())
        barrier = Barrier(2)

        def submit_once():
            barrier.wait(timeout=2)
            try:
                return jobs.submit("browser:alice", request)
            except BasicValidationBusyError:
                return "busy"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _index: submit_once(), range(2)))

        self.assertEqual(sum(value != "busy" for value in outcomes), 1)
        self.assertEqual(sum(job.owner_id == "browser:alice" for job in jobs._jobs.values()), 1)

    def test_simultaneous_distinct_users_respect_global_job_limit(self):
        jobs = self.create_jobs(FakeProcessContext())
        request = BasicValidationRequest(None, None, None, None, ())
        barrier = Barrier(3)

        def submit_as(owner):
            barrier.wait(timeout=2)
            try:
                return jobs.submit(owner, request)
            except BasicValidationBusyError:
                return "busy"

        with ThreadPoolExecutor(max_workers=3) as pool:
            outcomes = list(pool.map(submit_as, ("browser:alice", "browser:bob", "browser:carol")))

        self.assertEqual(sum(value != "busy" for value in outcomes), 2)
        self.assertEqual(len(jobs._jobs), 2)

    def test_startup_removes_crash_leftovers_but_keeps_live_instance_files(self):
        with tempfile.TemporaryDirectory() as root:
            stale_directory = Path(root, "dvs-validation-stale")
            stale_directory.mkdir()
            (stale_directory / ".dvs-owner-pid").write_text("2147483647", encoding="ascii")
            live_directory = Path(root, "dvs-validation-live")
            live_directory.mkdir()
            (live_directory / ".dvs-owner-pid").write_text(str(os.getpid()), encoding="ascii")
            reused_pid_directory = Path(root, "dvs-validation-reused-pid")
            reused_pid_directory.mkdir()
            (reused_pid_directory / ".dvs-owner-pid").write_text(str(os.getpid()), encoding="ascii")
            os.utime(reused_pid_directory, (local_jobs_module._PROCESS_STARTED_AT - 1,) * 2)
            unowned_directory = Path(root, "dvs-validation-unowned")
            unowned_directory.mkdir()
            os.utime(unowned_directory, (local_jobs_module._PROCESS_STARTED_AT - 600,) * 2)

            with patch("services.local_basic_validation_jobs.tempfile.gettempdir", return_value=root):
                jobs = self.create_jobs(FakeProcessContext())

            self.assertFalse(stale_directory.exists())
            self.assertFalse(reused_pid_directory.exists())
            self.assertFalse(unowned_directory.exists())
            self.assertTrue(live_directory.exists())
            jobs.shutdown()

    def test_pipe_creation_failure_removes_allocated_upload_directory(self):
        class BrokenPipeContext:
            def Pipe(self, duplex=False):
                raise OSError("pipe resource unavailable")

        with tempfile.TemporaryDirectory() as root:
            with patch("services.local_basic_validation_jobs.tempfile.gettempdir", return_value=root):
                jobs = self.create_jobs(BrokenPipeContext())
                with self.assertRaises(OSError):
                    jobs.submit("browser:alice", BasicValidationRequest(None, None, None, None, ()))

            self.assertEqual(list(Path(root).iterdir()), [])

    def test_worker_factory_failure_becomes_terminal_service_error_and_cleans_uploads(self):
        class BrokenProcessContext(FakeProcessContext):
            def Process(self, *, target, args, daemon):
                raise OSError("worker process unavailable")

        jobs = self.create_jobs(BrokenProcessContext())
        job_id = jobs.submit("browser:alice", BasicValidationRequest(None, None, None, None, ()))
        self.wait_for_start(jobs, job_id)

        poll = jobs.poll("browser:alice", job_id)

        self.assertTrue(poll.complete)
        self.assertEqual(poll.error.code, "service_error")
        self.assertIsNone(jobs._jobs[job_id].working_directory)

    def test_partial_worker_start_failure_stops_process_and_cleans_uploads(self):
        class PartiallyStartedProcess(FakeProcess):
            def start(self):
                self.alive = True
                raise OSError("process start failed after child launch")

        class PartialStartContext(FakeProcessContext):
            def Process(self, *, target, args, daemon):
                process = PartiallyStartedProcess(target=target, args=args, daemon=daemon)
                self.processes.append(process)
                return process

        context = PartialStartContext()
        jobs = self.create_jobs(context)
        job_id = jobs.submit("browser:alice", BasicValidationRequest(None, None, None, None, ()))
        self.wait_for_start(jobs, job_id)

        poll = jobs.poll("browser:alice", job_id)

        self.assertTrue(poll.complete)
        self.assertEqual(poll.error.code, "service_error")
        self.assertTrue(context.processes[0].terminated)
        self.assertTrue(context.processes[0].closed)
        self.assertIsNone(jobs._jobs[job_id].working_directory)

    def test_worker_whose_partial_start_cannot_be_stopped_keeps_capacity_reserved(self):
        class UnstoppablePartialStart(FakeProcess):
            def start(self):
                self.alive = True
                raise OSError("process start status is uncertain")

            def terminate(self):
                return None

            def kill(self):
                return None

        class UnstoppablePartialStartContext(FakeProcessContext):
            def Process(self, *, target, args, daemon):
                process = UnstoppablePartialStart(target=target, args=args, daemon=daemon)
                self.processes.append(process)
                return process

        jobs = self.create_jobs(UnstoppablePartialStartContext())
        request = BasicValidationRequest(None, None, None, None, ())
        job_id = jobs.submit("browser:alice", request)
        self.wait_for_start(jobs, job_id)

        self.assertFalse(jobs.poll("browser:alice", job_id).complete)
        jobs.submit("browser:bob", request)
        with self.assertRaises(BasicValidationBusyError):
            jobs.submit("browser:carol", request)

    def test_broken_result_pipe_stops_worker_before_releasing_job_capacity(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        job_id = jobs.submit(
            "browser:alice", BasicValidationRequest(None, None, None, None, ())
        )
        self.wait_for_start(jobs, job_id)

        def fail_pipe_poll():
            raise OSError("pipe failed")

        jobs._jobs[job_id].connection.poll = fail_pipe_poll

        poll = jobs.poll("browser:alice", job_id)

        self.assertTrue(poll.complete)
        self.assertEqual(poll.error.code, "service_error")
        self.assertTrue(context.processes[0].terminated)
        self.assertIsNone(jobs._jobs[job_id].working_directory)

    def test_worker_timeout_terminates_process_cleans_files_and_releases_capacity(self):
        context = FakeProcessContext()
        jobs = LocalBasicValidationJobs(process_context=context, timeout_seconds=1)
        self.adapters.append(jobs)
        request = BasicValidationRequest(None, None, None, None, ())
        job_id = jobs.submit("browser:alice", request)
        self.wait_for_start(jobs, job_id)
        job = jobs._jobs[job_id]
        workdir = Path(job.working_directory)
        (workdir / "candidate.xlsx").write_bytes(b"temporary upload")
        job.submitted_at = monotonic() - 2

        poll = jobs.poll("browser:alice", job_id)

        self.assertTrue(poll.complete)
        self.assertEqual(poll.error.code, "service_error")
        self.assertIn("took too long", poll.error.message)
        self.assertTrue(context.processes[0].terminated)
        self.assertFalse(workdir.exists())
        replacement = jobs.submit("browser:alice", request)
        self.assertNotEqual(replacement, job_id)

    def test_housekeeper_stops_and_cleans_a_worker_without_browser_polling(self):
        context = FakeProcessContext()
        jobs = LocalBasicValidationJobs(process_context=context, timeout_seconds=0.01)
        self.adapters.append(jobs)
        job_id = jobs.submit(
            "browser:alice", BasicValidationRequest(None, None, None, None, ())
        )
        self.wait_for_start(jobs, job_id)
        job = jobs._jobs[job_id]
        workdir = Path(job.working_directory)
        (workdir / "candidate.xlsx").write_bytes(b"temporary upload")
        job.submitted_at = monotonic() - 1

        deadline = monotonic() + 3
        while job.result is None and monotonic() < deadline:
            sleep(0.01)

        self.assertIsNotNone(job.result)
        self.assertEqual(job.result.code, "service_error")
        self.assertTrue(context.processes[0].terminated)
        self.assertFalse(workdir.exists())

    def test_housekeeper_expires_completed_results_without_browser_polling(self):
        jobs = self.create_jobs(FakeProcessContext())
        job_id = jobs.submit(
            "browser:alice", BasicValidationRequest(None, None, None, None, ())
        )
        self.wait_for_start(jobs, job_id)
        self.assertTrue(jobs.cancel("browser:alice", job_id))
        job = jobs._jobs[job_id]
        self.assertIsNone(job.working_directory)
        job.expires_at = monotonic() - 1

        deadline = monotonic() + 3
        while job_id in jobs._jobs and monotonic() < deadline:
            sleep(0.01)

        self.assertNotIn(job_id, jobs._jobs)

    def test_unstoppable_timed_out_worker_surfaces_retryable_error_and_keeps_capacity(self):
        class UnstoppableProcess(FakeProcess):
            def terminate(self):
                return None

            def kill(self):
                return None

        class UnstoppableContext(FakeProcessContext):
            def Process(self, *, target, args, daemon):
                process = UnstoppableProcess(target=target, args=args, daemon=daemon)
                process.alive = True
                self.processes.append(process)
                return process

        context = UnstoppableContext()
        jobs = LocalBasicValidationJobs(process_context=context, timeout_seconds=1)
        self.adapters.append(jobs)
        request = BasicValidationRequest(None, None, None, None, ())
        job_id = jobs.submit("browser:alice", request)
        self.wait_for_start(jobs, job_id)
        jobs._jobs[job_id].submitted_at = monotonic() - 2

        with self.assertRaisesRegex(RuntimeError, "could not be stopped safely"):
            jobs.poll("browser:alice", job_id)

        self.assertFalse(jobs.cancel("browser:alice", job_id))
        self.assertIsNone(jobs._jobs[job_id].result)
        self.assertEqual(len(jobs._jobs), 1)

    def test_cancel_terminates_only_that_job_and_removes_its_files(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        request = BasicValidationRequest(None, None, None, None, ())
        job_id = jobs.submit("browser:alice", request)
        self.wait_for_start(jobs, job_id)
        working_directory = Path(jobs._jobs[job_id].working_directory)
        (working_directory / "candidate.xlsx").write_bytes(b"temporary upload")

        self.assertTrue(jobs.cancel("browser:alice", job_id))

        self.assertTrue(context.processes[0].terminated)
        self.assertFalse(working_directory.exists())
        poll = jobs.poll("browser:alice", job_id)
        self.assertTrue(poll.complete)
        self.assertEqual(poll.error.code, "cancelled")
        self.assertTrue(jobs.cancel("browser:alice", job_id))
        jobs.submit("browser:bob", request)

    def test_shutdown_stops_workers_and_removes_uploaded_workbooks(self):
        jobs = self.create_jobs(FakeProcessContext())
        job_id = jobs.submit(
            "browser:alice", BasicValidationRequest(None, None, None, None, ())
        )
        self.wait_for_start(jobs, job_id)
        working_directory = Path(jobs._jobs[job_id].working_directory)
        (working_directory / "candidate.xlsx").write_bytes(b"private workbook")

        jobs.shutdown()

        self.assertFalse(working_directory.exists())
        self.assertEqual(jobs._jobs, {})

    def test_completed_job_releases_its_process_and_cannot_be_cancelled(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        job_id = jobs.submit("browser:alice", BasicValidationRequest(None, None, None, None, ()))
        self.wait_for_start(jobs, job_id)
        process = context.processes[0]
        working_directory = Path(jobs._jobs[job_id].working_directory)
        (working_directory / "candidate.xlsx").write_bytes(b"temporary upload")
        process.alive = False
        result = BasicValidationResult(
            status="passed",
            candidate_filename="final.xlsx",
            template_filename="template.xlsx",
            selected_count=1,
            error_count=0,
            warning_count=0,
            complete=True,
            outcomes=(),
            events=(),
            fill_colour_count=0,
        )
        context.pipes[0].payload = result

        poll = jobs.poll("browser:alice", job_id)

        self.assertTrue(poll.complete)
        self.assertEqual(poll.result, result)
        self.assertFalse(working_directory.exists())
        self.assertTrue(process.closed)
        self.assertFalse(jobs.cancel("browser:alice", job_id))
        self.assertIsNone(jobs._jobs[job_id].process)

    def test_submit_returns_while_worker_startup_is_still_pending(self):
        gate = Event()
        context = FakeProcessContext(start_gate=gate)
        jobs = self.create_jobs(context)
        started_at = monotonic()

        job_id = jobs.submit("browser:alice", BasicValidationRequest(None, None, None, None, ()))

        self.assertLess(monotonic() - started_at, 0.5)
        self.assertTrue(context.start_entered.wait(timeout=2))
        self.assertFalse(jobs._jobs[job_id].start_event.is_set())
        self.assertEqual(jobs.poll("browser:alice", job_id), BasicValidationPoll(complete=False))
        self.assertTrue(jobs.cancel("browser:alice", job_id))
        gate.set()
        jobs._jobs[job_id].starter.join(timeout=2)

        self.assertTrue(context.processes[0].terminated)
        self.assertIsNone(jobs._jobs[job_id].working_directory)

    def test_poll_returns_the_latest_worker_progress_stage(self):
        context = FakeProcessContext()
        jobs = self.create_jobs(context)
        job_id = jobs.submit("browser:alice", BasicValidationRequest(None, None, None, None, ()))
        self.wait_for_start(jobs, job_id)
        context.pipes[0].payload = BasicValidationProgress(RUNNING_CHECKS)

        poll = jobs.poll("browser:alice", job_id)

        self.assertFalse(poll.complete)
        self.assertEqual(poll.stage, RUNNING_CHECKS)


if __name__ == "__main__":
    unittest.main()
