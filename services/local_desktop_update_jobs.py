"""In-memory background download jobs for the local Windows desktop app."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock
from uuid import uuid4

from application.desktop_updates import DesktopUpdate, DownloadedUpdate


class LocalDesktopUpdateJobs:
    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop-update")
        self._jobs: dict[str, dict] = {}
        self._lock = Lock()

    def start(self, update: DesktopUpdate, target_executable: str, download, prepare) -> str:
        job_id = uuid4().hex
        job = {"status": "downloading", "stage": "download", "downloaded": 0, "total": update.application.size + update.updater.size,
               "result": None, "error": None}

        def progress(done: int, total: int) -> None:
            with self._lock:
                job["downloaded"], job["total"] = done, total
                if total > 0 and done >= total:
                    job["status"] = "verifying"

        def work() -> DownloadedUpdate:
            downloaded = download(update, target_executable, progress)
            with self._lock:
                job["status"] = "preparing"
                job["stage"] = "preparation"
            prepare(downloaded)
            return downloaded

        future = self._executor.submit(work)
        with self._lock:
            self._jobs[job_id] = {"job": job, "future": future}
        future.add_done_callback(lambda completed: self._finish(job, completed))
        return job_id

    @staticmethod
    def _finish(job: dict, future: Future) -> None:
        try:
            job["result"] = future.result()
            job["status"] = "ready"
        except Exception:
            job["status"] = "failed"
            if job.get("stage") == "preparation":
                job["error"] = "The update could not be checked before restart. Your current version is still available. Try again later."
            else:
                job["error"] = "We could not download the update. Check your internet connection and try again later."

    def poll(self, job_id: str) -> dict:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return {"status": "failed", "message": "This update is no longer available. Check for updates again."}
            job = record["job"]
            return {key: value for key, value in job.items() if key not in {"result", "error"}} | {
                "message": job["error"]
            }

    def result(self, job_id: str) -> DownloadedUpdate | None:
        with self._lock:
            record = self._jobs.get(job_id)
            return record["job"]["result"] if record else None
