from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from application.desktop_updates import DownloadedUpdate
from services.windows_desktop_restart import WindowsDesktopRestart


class WindowsDesktopRestartTests(unittest.TestCase):
    def test_restart_handoff_preserves_the_active_loopback_port(self):
        with tempfile.TemporaryDirectory() as directory:
            helper = Path(directory) / "ValidationServiceUpdater.exe"
            helper.write_bytes(b"verified helper")
            update = DownloadedUpdate(
                application_path=str(Path(directory) / ".update.exe"),
                application_sha256="a" * 64,
                updater_path=str(helper),
            )
            restart = WindowsDesktopRestart(port=48231)
            kernel = SimpleNamespace(
                CreateEventW=lambda *_args: 100,
                WaitForSingleObject=lambda *_args: 0,
                CloseHandle=lambda *_args: True,
            )
            with (
                patch("services.windows_desktop_restart.os.name", "nt"),
                patch("services.windows_desktop_restart.sys.frozen", True, create=True),
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("services.windows_desktop_restart.subprocess.Popen") as start_helper,
                patch("services.windows_desktop_restart.Timer") as fallback_timer,
            ):
                restart.request_restart(update, str(Path(directory) / "ValidationService.exe"))

            command = start_helper.call_args.args[0]
            port_position = command.index("--port")
            self.assertEqual(command[port_position + 1], "48231")
            self.assertIn("--ready-event", command)
            self.assertNotIn("--sha256", command)
            self.assertEqual(
                start_helper.call_args.kwargs["creationflags"],
                getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200),
            )
            self.assertFalse(restart.shutdown_requested.is_set())
            restart.confirm_client_ready()
            self.assertTrue(restart.shutdown_requested.is_set())
            fallback_timer.return_value.cancel.assert_called_once_with()
            self.assertEqual(kernel.WaitForSingleObject.argtypes, [wintypes.HANDLE, wintypes.DWORD])

    def test_restart_keeps_dashboard_running_when_helper_does_not_acknowledge(self):
        with tempfile.TemporaryDirectory() as directory:
            helper_path = Path(directory) / "ValidationServiceUpdater.exe"
            helper_path.write_bytes(b"verified helper")
            update = DownloadedUpdate("unused", "a" * 64, str(helper_path))
            restart = WindowsDesktopRestart(port=48231)
            helper = Mock()
            helper.poll.return_value = None
            kernel = SimpleNamespace(
                CreateEventW=lambda *_args: 100,
                WaitForSingleObject=lambda *_args: 0x00000102,
                CloseHandle=lambda *_args: True,
            )
            with (
                patch("services.windows_desktop_restart.os.name", "nt"),
                patch("services.windows_desktop_restart.sys.frozen", True, create=True),
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("services.windows_desktop_restart.subprocess.Popen", return_value=helper),
            ):
                with self.assertRaisesRegex(RuntimeError, "did not become ready"):
                    restart.request_restart(update, str(Path(directory) / "ValidationService.exe"))

            helper.terminate.assert_called_once_with()
            self.assertFalse(restart.shutdown_requested.is_set())

    def test_restart_falls_back_if_browser_never_acknowledges(self):
        with tempfile.TemporaryDirectory() as directory:
            helper_path = Path(directory) / "ValidationServiceUpdater.exe"
            helper_path.write_bytes(b"verified helper")
            update = DownloadedUpdate("unused", "a" * 64, str(helper_path))
            restart = WindowsDesktopRestart(port=48231)
            kernel = SimpleNamespace(
                CreateEventW=lambda *_args: 100,
                WaitForSingleObject=lambda *_args: 0,
                CloseHandle=lambda *_args: True,
            )
            with (
                patch("services.windows_desktop_restart.os.name", "nt"),
                patch("services.windows_desktop_restart.sys.frozen", True, create=True),
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("services.windows_desktop_restart.subprocess.Popen"),
                patch("services.windows_desktop_restart.Timer") as fallback_timer,
            ):
                restart.request_restart(update, str(Path(directory) / "ValidationService.exe"))
                fallback = fallback_timer.call_args.args[1]
                fallback()

            self.assertTrue(restart.shutdown_requested.is_set())


if __name__ == "__main__":
    unittest.main()
