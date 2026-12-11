"""Windows process handoff for a downloaded desktop update."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Timer

from application.desktop_updates import DownloadedUpdate


class WindowsDesktopRestart:
    def __init__(self, port: int | None = None) -> None:
        self.shutdown_requested = Event()
        self.port = port

    def is_shutdown_requested(self) -> bool:
        return self.shutdown_requested.is_set()

    def request_restart(self, update: DownloadedUpdate, target_executable: str) -> None:
        if os.name != "nt" or not getattr(sys, "frozen", False):
            raise RuntimeError("Updates are available only in the packaged Windows application.")
        target = Path(target_executable).resolve()
        updater = Path(update.updater_path).resolve()
        if updater.name.casefold() != "validationserviceupdater.exe" or not updater.is_file():
            raise RuntimeError("The verified update helper is not available.")
        command = [
            str(updater), "--install", "--parent-pid", str(os.getpid()),
            "--downloaded", update.application_path, "--target", str(target),
            "--sha256", update.application_sha256,
        ]
        if self.port is not None:
            if not 1 <= self.port <= 65535:
                raise RuntimeError("The dashboard port is not available for the update restart.")
            command.extend(["--port", str(self.port)])
        subprocess.Popen(
            command,
            cwd=str(target.parent),
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
        Timer(2.5, self.shutdown_requested.set).start()
