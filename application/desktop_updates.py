"""Stable application API for opt-in Windows desktop updates."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Callable, Protocol


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class DesktopUpdate:
    version: str
    application: ReleaseAsset
    updater: ReleaseAsset


@dataclass(frozen=True)
class DownloadedUpdate:
    application_path: str
    application_sha256: str
    updater_path: str


class DesktopUpdateGateway(Protocol):
    def latest_update(self, current_version: str) -> DesktopUpdate | None: ...

    def download(
        self,
        update: DesktopUpdate,
        target_executable: str,
        progress: Callable[[int, int], None],
    ) -> DownloadedUpdate: ...


class DesktopRestartPort(Protocol):
    def request_restart(self, update: DownloadedUpdate, target_executable: str) -> None: ...

    def confirm_client_ready(self) -> None: ...

    def is_shutdown_requested(self) -> bool: ...


class DesktopUpdateJobs(Protocol):
    def start(
        self,
        update: DesktopUpdate,
        target_executable: str,
        download: Callable[[DesktopUpdate, str, Callable[[int, int], None]], DownloadedUpdate],
        prepare: Callable[[DownloadedUpdate], None],
    ) -> str: ...

    def poll(self, job_id: str) -> dict: ...

    def result(self, job_id: str) -> DownloadedUpdate | None: ...


@dataclass
class DesktopUpdateApplication:
    """Use cases for checking, downloading and installing a desktop update."""

    gateway: DesktopUpdateGateway
    jobs: DesktopUpdateJobs
    restart: DesktopRestartPort
    current_version: str
    target_executable: str
    enabled: bool
    prepare_download: Callable[[DownloadedUpdate, str], None] = lambda _downloaded, _target: None

    def __post_init__(self) -> None:
        self._available: DesktopUpdate | None = None
        self._download_job_id: str | None = None
        self._restart_requested = False
        self._lock = Lock()

    def check_for_update(self) -> dict | None:
        if not self.enabled:
            return None
        update = self.gateway.latest_update(self.current_version)
        with self._lock:
            self._available = update
        return {"version": update.version} if update else None

    def start_download(self) -> str:
        with self._lock:
            if self._download_job_id:
                try:
                    status = self.jobs.poll(self._download_job_id).get("status")
                except Exception as exc:
                    raise RuntimeError("The current update status is unavailable. Try again shortly.") from exc
                if status != "failed":
                    raise RuntimeError("An update download has already started.")
            update = self._available
            if update is None:
                raise RuntimeError("There is no verified desktop update available.")
            job_id = self.jobs.start(
                update, self.target_executable, self.gateway.download,
                lambda downloaded: self.prepare_download(downloaded, self.target_executable),
            )
            self._download_job_id = job_id
            return job_id

    def poll_download(self, job_id: str) -> dict:
        return self.jobs.poll(job_id)

    def install(self, job_id: str) -> None:
        with self._lock:
            if self._restart_requested:
                raise RuntimeError("The dashboard restart has already been requested.")
            downloaded = self.jobs.result(job_id)
            if downloaded is None:
                raise RuntimeError("The desktop update has not finished downloading.")
            self._restart_requested = True
        try:
            self.restart.request_restart(downloaded, self.target_executable)
        except Exception:
            with self._lock:
                self._restart_requested = False
            raise

    def should_shutdown(self) -> bool:
        """Tell the launcher when the web server can close for replacement."""
        return self.restart.is_shutdown_requested()

    def confirm_restart_client_ready(self) -> None:
        """Allow the prepared helper to proceed after the browser received its restart state."""
        with self._lock:
            restart_requested = self._restart_requested
        if restart_requested:
            self.restart.confirm_client_ready()
