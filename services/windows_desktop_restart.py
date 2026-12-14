"""Windows process handoff for a downloaded desktop update."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Lock, Timer
from uuid import uuid4

from application.desktop_updates import DownloadedUpdate


class WindowsDesktopRestart:
    _READY_TIMEOUT_MS = 10_000
    _CLIENT_ACK_FALLBACK_SECONDS = 5.0

    def __init__(self, port: int | None = None) -> None:
        self.shutdown_requested = Event()
        self.port = port
        self._pending_lock = Lock()
        self._helper_ready = False
        self._fallback_timer: Timer | None = None

    def is_shutdown_requested(self) -> bool:
        return self.shutdown_requested.is_set()

    def request_restart(self, update: DownloadedUpdate, target_executable: str) -> None:
        if os.name != "nt" or not getattr(sys, "frozen", False):
            raise RuntimeError("Updates are available only in the packaged Windows application.")
        target = Path(target_executable).resolve()
        updater = Path(update.updater_path).resolve()
        if updater.name.casefold() != "validationserviceupdater.exe" or not updater.is_file():
            raise RuntimeError("The verified update helper is not available.")
        if self.port is not None and not 1 <= self.port <= 65535:
            raise RuntimeError("The dashboard port is not available for the update restart.")

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        event_name = f"Local\\OfwatValidationServiceUpdate_{uuid4().hex}"
        ready_event = kernel32.CreateEventW(None, False, False, event_name)
        if not ready_event:
            error = ctypes.get_last_error()
            raise OSError(error, "Could not create the updater readiness event.")

        command = [
            str(updater), "--install", "--parent-pid", str(os.getpid()),
            "--downloaded", update.application_path, "--target", str(target),
            "--ready-event", event_name,
        ]
        if self.port is not None:
            command.extend(["--port", str(self.port)])
        helper = None
        try:
            helper = subprocess.Popen(
                command,
                cwd=str(target.parent),
                creationflags=(
                    getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
                    | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                ),
                close_fds=True,
            )
            ready_result = kernel32.WaitForSingleObject(ready_event, self._READY_TIMEOUT_MS)
            if ready_result == 0x00000102:
                raise RuntimeError("The update helper did not become ready in time.")
            if ready_result != 0:
                error = ctypes.get_last_error() if ready_result == 0xFFFFFFFF else 0
                raise OSError(error, "Could not confirm that the update helper is ready.")
        except Exception:
            if helper is not None and helper.poll() is None:
                helper.terminate()
            raise
        finally:
            kernel32.CloseHandle(ready_event)

        with self._pending_lock:
            self._helper_ready = True
            self._fallback_timer = Timer(
                self._CLIENT_ACK_FALLBACK_SECONDS,
                self._shutdown_if_still_pending,
            )
            self._fallback_timer.daemon = True
            self._fallback_timer.start()

    def confirm_client_ready(self) -> None:
        """Stop after the browser has received the restart state, with a fallback for closed tabs."""
        with self._pending_lock:
            if not self._helper_ready:
                return
            if self._fallback_timer is not None:
                self._fallback_timer.cancel()
                self._fallback_timer = None
            self.shutdown_requested.set()

    def _shutdown_if_still_pending(self) -> None:
        with self._pending_lock:
            if self._helper_ready:
                self.shutdown_requested.set()
