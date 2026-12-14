from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from desktop_updater import install_update


class DesktopUpdaterTests(unittest.TestCase):
    def test_process_wait_api_uses_pointer_sized_handle_signatures(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ValidationService.exe"
            downloaded = root / ".ValidationService-v2-update.exe"
            target.write_bytes(b"old application")
            downloaded.write_bytes(b"prepared application")
            kernel = SimpleNamespace(
                OpenProcess=lambda *_args: 1,
                WaitForSingleObject=lambda *_args: 0,
                CloseHandle=lambda *_args: None,
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen"),
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 0)
            self.assertEqual(kernel.OpenProcess.restype, wintypes.HANDLE)
            self.assertEqual(
                kernel.OpenProcess.argtypes,
                [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
            )
            self.assertEqual(
                kernel.WaitForSingleObject.argtypes,
                [wintypes.HANDLE, wintypes.DWORD],
            )
            self.assertEqual(ctypes.sizeof(wintypes.HANDLE), ctypes.sizeof(ctypes.c_void_p))

    def test_restart_helper_only_waits_swaps_and_starts_same_port_without_smoke_test(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ValidationService.exe"
            downloaded = root / ".ValidationService-v2-update.exe"
            stale_backup = root / ".ValidationService.previous.exe"
            target.write_bytes(b"old application")
            downloaded.write_bytes(b"prepared application")
            stale_backup.write_bytes(b"older backup that may be locked")

            kernel = SimpleNamespace(
                OpenProcess=lambda *_args: 1,
                WaitForSingleObject=lambda *_args: 0,
                CloseHandle=lambda *_args: None,
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen") as start_application,
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 0)
            self.assertEqual(target.read_bytes(), b"prepared application")
            self.assertEqual(stale_backup.read_bytes(), b"older backup that may be locked")
            command = start_application.call_args.args[0]
            self.assertEqual(command, [str(target), "--port", "48231", "--restarted"])

    def test_helper_signals_readiness_before_waiting_for_dashboard_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ValidationService.exe"
            downloaded = root / ".ValidationService-v2-update.exe"
            target.write_bytes(b"old application")
            downloaded.write_bytes(b"prepared application")
            kernel = SimpleNamespace(
                OpenProcess=Mock(return_value=1),
                OpenEventW=Mock(return_value=2),
                SetEvent=Mock(return_value=True),
                WaitForSingleObject=Mock(return_value=0),
                CloseHandle=Mock(),
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen"),
            ):
                result = install_update(42, downloaded, target, port=48231, ready_event_name="Local\\ready")

            self.assertEqual(result, 0)
            kernel.OpenEventW.assert_called_once_with(0x0002, False, "Local\\ready")
            kernel.SetEvent.assert_called_once_with(2)
            self.assertEqual(kernel.WaitForSingleObject.call_args.args[0], 1)

    def test_replace_failure_restores_and_restarts_previous_dashboard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ValidationService.exe"
            downloaded = root / ".ValidationService-v2-update.exe"
            target.write_bytes(b"old application")
            downloaded.write_bytes(b"prepared application")
            kernel = SimpleNamespace(
                OpenProcess=lambda *_args: 1,
                WaitForSingleObject=lambda *_args: 0,
                CloseHandle=lambda *_args: None,
            )
            real_replace = os.replace
            calls = 0

            def fail_staged_replace(source, destination):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise PermissionError("target cannot be replaced")
                return real_replace(source, destination)

            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.os.replace", side_effect=fail_staged_replace),
                patch("desktop_updater.subprocess.Popen") as start_dashboard,
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 5)
            self.assertEqual(target.read_bytes(), b"old application")
            self.assertEqual(
                start_dashboard.call_args.args[0],
                [str(target), "--port", "48231", "--restarted"],
            )

    def test_backup_cleanup_permission_error_does_not_break_a_successful_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ValidationService.exe"
            downloaded = root / ".ValidationService-v2-update.exe"
            target.write_bytes(b"old application")
            downloaded.write_bytes(b"prepared application")
            kernel = SimpleNamespace(
                OpenProcess=lambda *_args: 1,
                WaitForSingleObject=lambda *_args: 0,
                CloseHandle=lambda *_args: None,
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen"),
                patch("desktop_updater.Path.unlink", side_effect=PermissionError("locked backup")),
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 0)
            self.assertEqual(target.read_bytes(), b"prepared application")

    def test_failure_to_launch_updated_app_restores_the_previous_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "ValidationService.exe"
            downloaded = root / ".ValidationService-v2-update.exe"
            target.write_bytes(b"old application")
            downloaded.write_bytes(b"prepared application")
            kernel = SimpleNamespace(
                OpenProcess=lambda *_args: 1,
                WaitForSingleObject=lambda *_args: 0,
                CloseHandle=lambda *_args: None,
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen", side_effect=[PermissionError("blocked launch"), None]) as start_dashboard,
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 8)
            self.assertEqual(target.read_bytes(), b"old application")
            self.assertEqual(downloaded.read_bytes(), b"prepared application")
            self.assertEqual(start_dashboard.call_count, 2)
            self.assertEqual(start_dashboard.call_args.args[0], [str(target), "--port", "48231", "--restarted"])


if __name__ == "__main__":
    unittest.main()
