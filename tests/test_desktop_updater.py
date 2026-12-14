from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from desktop_updater import install_update, _set_console_icon


class DesktopUpdaterTests(unittest.TestCase):
    def test_updater_console_uses_its_embedded_application_icon(self):
        kernel = SimpleNamespace(
            GetModuleHandleW=Mock(return_value=10),
            GetConsoleWindow=Mock(return_value=11),
            LoadImageW=Mock(return_value=12),
        )
        user32 = SimpleNamespace(SendMessageW=Mock())
        with (
            patch("desktop_updater.os.name", "nt"),
            patch.object(ctypes, "WinDLL", side_effect=[kernel, user32]),
            patch("desktop_updater._record_update_issue") as record_issue,
        ):
            _set_console_icon()

        self.assertEqual(kernel.GetModuleHandleW.call_args.args, (None,))
        self.assertEqual(kernel.LoadImageW.call_args.args[0], 10)
        self.assertEqual(kernel.LoadImageW.call_args.args[2:], (1, 0, 0, 0x0040))
        self.assertEqual(
            user32.SendMessageW.call_args_list,
            [call(11, 0x0080, 0, 12), call(11, 0x0080, 1, 12)],
        )
        self.assertEqual(record_issue.call_count, 0)

    def test_console_icon_failure_does_not_raise(self):
        with patch("desktop_updater.os.name", "posix"):
            _set_console_icon()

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
                SHChangeNotify=Mock(),
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen"),
                patch("desktop_updater._wait_for_dashboard", return_value=True),
                patch("desktop_updater._write_status") as write_status,
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 0)
            shell_calls = kernel.SHChangeNotify.call_args_list
            self.assertEqual(len(shell_calls), 2)
            self.assertEqual(
                shell_calls[0],
                call(0x00000001, 0x1005, str(target), shell_calls[0].args[3]),
            )
            self.assertTrue(
                Path(shell_calls[0].args[3]).name.startswith(".ValidationService.previous-")
            )
            self.assertEqual(
                shell_calls[1],
                call(0x00000001, 0x1005, str(downloaded), str(target)),
            )
            status_messages = [call.args[0] for call in write_status.call_args_list]
            self.assertIn("Waiting for the current dashboard to close...", status_messages)
            self.assertIn("Applying the update...", status_messages)
            self.assertIn("The dashboard is ready.", status_messages)
            self.assertIn(
                "Your open browser tab will refresh. If none is open, a new tab will open.",
                status_messages,
            )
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
                SHChangeNotify=Mock(),
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen") as start_application,
                patch("desktop_updater._wait_for_dashboard", return_value=True),
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 0)
            self.assertEqual(target.read_bytes(), b"prepared application")
            self.assertEqual(stale_backup.read_bytes(), b"older backup that may be locked")
            command = start_application.call_args.args[0]
            self.assertEqual(command, [str(target), "--port", "48231", "--restarted"])
            self.assertNotIn("creationflags", start_application.call_args.kwargs)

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
                SHChangeNotify=Mock(),
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen"),
                patch("desktop_updater._wait_for_dashboard", return_value=True),
            ):
                result = install_update(42, downloaded, target, port=48231, ready_event_name="Local\\ready")

            self.assertEqual(result, 0)
            kernel.OpenEventW.assert_called_once_with(0x0002, False, "Local\\ready")
            kernel.SetEvent.assert_called_once_with(2)
            self.assertEqual(kernel.WaitForSingleObject.call_args.args[0], 1)

    def test_wait_for_dashboard_exit_reports_periodic_progress(self):
        from desktop_updater import _wait_for_process_exit

        kernel = SimpleNamespace(WaitForSingleObject=Mock(side_effect=[0x00000102, 0x00000102, 0]))
        with (
            patch("desktop_updater.time.monotonic", return_value=0),
            patch("desktop_updater._write_status") as write_status,
        ):
            result = _wait_for_process_exit(kernel, 120_000)

        self.assertEqual(result, 0)
        self.assertEqual(kernel.WaitForSingleObject.call_args_list[0].args[1], 5_000)
        self.assertEqual(write_status.call_count, 2)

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
                SHChangeNotify=Mock(),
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
                patch("desktop_updater._wait_for_dashboard", return_value=True),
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
                SHChangeNotify=Mock(),
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen"),
                patch("desktop_updater.Path.unlink", side_effect=PermissionError("locked backup")),
                patch("desktop_updater._wait_for_dashboard", return_value=True),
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
                SHChangeNotify=Mock(),
            )
            with (
                patch.object(ctypes, "WinDLL", return_value=kernel),
                patch("desktop_updater.subprocess.Popen", side_effect=[PermissionError("blocked launch"), None]) as start_dashboard,
                patch("desktop_updater._wait_for_dashboard", return_value=True),
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 8)
            self.assertEqual(target.read_bytes(), b"old application")
            self.assertEqual(downloaded.read_bytes(), b"prepared application")
            self.assertEqual(start_dashboard.call_count, 2)
            self.assertEqual(start_dashboard.call_args.args[0], [str(target), "--port", "48231", "--restarted"])


if __name__ == "__main__":
    unittest.main()
