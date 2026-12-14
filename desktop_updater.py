"""Small standard-library helper that replaces the dashboard after it exits."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4


_SHCNE_RENAMEITEM = 0x00000001
_SHCNF_PATHW = 0x0005
_SHCNF_FLUSH = 0x1000
_CONSOLE_ICON_HANDLE = None


def _set_console_icon() -> None:
    """Set the updater console window icon from this executable's icon resource."""
    global _CONSOLE_ICON_HANDLE
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetConsoleWindow.argtypes = []
        kernel32.GetConsoleWindow.restype = wintypes.HWND
        kernel32.LoadImageW.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        kernel32.LoadImageW.restype = wintypes.HANDLE

        module = kernel32.GetModuleHandleW(None)
        icon_resource_id = ctypes.cast(ctypes.c_void_p(1), wintypes.LPCWSTR)
        icon = kernel32.LoadImageW(module, icon_resource_id, 1, 0, 0, 0x0040)
        window = kernel32.GetConsoleWindow()
        if icon and window:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SendMessageW.argtypes = [
                wintypes.HWND,
                wintypes.UINT,
                ctypes.c_size_t,
                ctypes.c_ssize_t,
            ]
            user32.SendMessageW.restype = ctypes.c_ssize_t
            user32.SendMessageW(window, 0x0080, 0, icon)  # WM_SETICON, ICON_SMALL
            user32.SendMessageW(window, 0x0080, 1, icon)  # WM_SETICON, ICON_BIG
            # Keep the loaded icon handle alive for the lifetime of the console.
            _CONSOLE_ICON_HANDLE = icon
    except Exception as exc:
        # A console icon is cosmetic; it must not prevent the update from running.
        _record_update_issue("Could not set the updater console window icon", exc)


def _record_update_issue(message: str, error: Exception | None = None) -> None:
    """Write updater diagnostics without showing a traceback dialog."""
    try:
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
        log_directory = local_app_data / "Ofwat" / "ValidationService"
        log_directory.mkdir(parents=True, exist_ok=True)
        log_path = log_directory / "update.log"
        if log_path.exists() and log_path.stat().st_size > 1024 * 1024:
            previous = log_directory / "update.previous.log"
            previous.unlink(missing_ok=True)
            log_path.replace(previous)
        detail = f": {type(error).__name__}: {error}" if error else ""
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"{datetime.now(timezone.utc).isoformat()} {message}{detail}\n")
    except OSError:
        pass


def _write_status(message: str) -> None:
    print(message, flush=True)


def _notify_shell_item_renamed(old_path: Path, new_path: Path) -> None:
    """Synchronously notify Windows Explorer about an executable move."""
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SHChangeNotify.argtypes = [
            wintypes.LONG,
            wintypes.UINT,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
        ]
        shell32.SHChangeNotify.restype = None
        shell32.SHChangeNotify(
            _SHCNE_RENAMEITEM,
            _SHCNF_PATHW | _SHCNF_FLUSH,
            str(old_path),
            str(new_path),
        )
    except Exception as exc:
        # Updating the Shell's view must never block a successful application update.
        _record_update_issue("Could not notify Windows Explorer about the executable move", exc)


def _wait_for_dashboard(port: int | None, timeout_seconds: float = 45) -> bool:
    if port is None:
        return True

    url = f"http://127.0.0.1:{port}/"
    deadline = time.monotonic() + timeout_seconds
    next_update = 5
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return True
        except (OSError, URLError):
            pass

        elapsed = timeout_seconds - max(0, deadline - time.monotonic())
        if elapsed >= next_update:
            _write_status("The dashboard is still starting. Please keep waiting.")
            next_update += 5
        time.sleep(0.25)
    return False


def _wait_for_process_exit(kernel32, process, timeout_ms: int = 120_000) -> int:
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
        result = kernel32.WaitForSingleObject(process, min(5_000, remaining_ms))
        if result != 0x00000102 or remaining_ms == 0:
            return result
        _write_status("Still waiting for the current dashboard to close...")


def _start_dashboard(executable: Path, port: int | None) -> None:
    command = [str(executable)]
    if port is not None:
        command.extend(["--port", str(port)])
    command.append("--restarted")
    subprocess.Popen(command, cwd=str(executable.parent), close_fds=True)


def _signal_ready(kernel32, event_name: str) -> bool:
    kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.OpenEventW.restype = wintypes.HANDLE
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    kernel32.SetEvent.restype = wintypes.BOOL
    event = kernel32.OpenEventW(0x0002, False, event_name)
    if not event:
        _record_update_issue("Could not open the dashboard restart readiness event")
        return False
    try:
        if not kernel32.SetEvent(event):
            _record_update_issue(
                "Could not signal that the update helper is ready",
                OSError(ctypes.get_last_error(), "SetEvent failed"),
            )
            return False
        return True
    finally:
        kernel32.CloseHandle(event)


def install_update(
    parent_pid: int,
    downloaded: Path,
    target: Path,
    port: int | None = None,
    ready_event_name: str | None = None,
) -> int:
    _write_status("Validation Service update")
    _write_status("The downloaded files were verified before restart.")
    if port is not None and not 1 <= port <= 65535:
        return 9
    if not downloaded.is_file():
        _record_update_issue("The prepared update executable is missing")
        return 3
    if target.suffix.casefold() != ".exe" or downloaded.parent != target.parent:
        _record_update_issue("The prepared update executable is in an unexpected location")
        return 4
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        process = kernel32.OpenProcess(0x00100000, False, parent_pid)
    except Exception as exc:
        _record_update_issue("Could not connect to the current dashboard process", exc)
        return 2
    if not process:
        _record_update_issue("Could not connect to the current dashboard process")
        return 2
    if ready_event_name and not _signal_ready(kernel32, ready_event_name):
        kernel32.CloseHandle(process)
        return 7
    _write_status("Waiting for the current dashboard to close...")
    try:
        wait_result = _wait_for_process_exit(kernel32, process)
        wait_error = ctypes.get_last_error() if wait_result == 0xFFFFFFFF else 0
    finally:
        kernel32.CloseHandle(process)
    if wait_result == 0x00000102:
        _record_update_issue("The current dashboard did not stop before the restart timeout")
        return 6
    if wait_result != 0:
        _record_update_issue(
            "Could not confirm that the current dashboard stopped",
            OSError(wait_error, "WaitForSingleObject failed") if wait_error else None,
        )
        return 6

    # The staged executable is SHA-256 checked and smoke-tested while the old
    # dashboard is running. Restart only checks that the staged path remains.
    _write_status("Applying the update...")
    backup = target.with_name(f".{target.stem}.previous-{uuid4().hex}{target.suffix}")
    try:
        os.replace(target, backup)
        _notify_shell_item_renamed(target, backup)
        os.replace(downloaded, target)
        _notify_shell_item_renamed(downloaded, target)
    except OSError as exc:
        restored = target
        if backup.exists():
            try:
                os.replace(backup, target)
                _notify_shell_item_renamed(backup, target)
            except OSError as restore_error:
                _record_update_issue("Update replacement failed and the previous executable could not be restored", restore_error)
                if backup.is_file():
                    restored = backup
        _record_update_issue("Could not replace the dashboard executable", exc)
        try:
            _write_status("The update could not be applied. Starting the previous version...")
            _start_dashboard(restored, port)
        except OSError as restart_error:
            _record_update_issue("Could not restart the previous dashboard after update replacement failed", restart_error)
            return 10
        return 5
    try:
        _write_status(f"Starting the updated dashboard on port {port}...")
        _start_dashboard(target, port)
    except OSError as exc:
        restored = target
        try:
            os.replace(target, downloaded)
            _notify_shell_item_renamed(target, downloaded)
            os.replace(backup, target)
            _notify_shell_item_renamed(backup, target)
        except OSError as restore_error:
            _record_update_issue("Could not start the updated dashboard or restore the previous executable", restore_error)
            if backup.is_file():
                restored = backup
        _record_update_issue("Could not start the updated dashboard", exc)
        try:
            _write_status("The updated dashboard did not start. Restoring the previous version...")
            _start_dashboard(restored, port)
        except OSError as restart_error:
            _record_update_issue("Could not restart the previous dashboard after update launch failed", restart_error)
            return 10
        return 8
    try:
        backup.unlink(missing_ok=True)
    except OSError as exc:
        # The update is already running; a leftover uniquely named backup is safe.
        _record_update_issue("The update started but its previous executable could not be removed", exc)
    _write_status("Waiting for the updated dashboard to respond...")
    if _wait_for_dashboard(port):
        _write_status("The dashboard is ready.")
        _write_status("Your open browser tab will refresh. If none is open, a new tab will open.")
    else:
        _record_update_issue("The updated dashboard did not respond before the restart helper timed out")
        _write_status("The dashboard has not responded yet. It may still be starting; check your browser shortly.")
    return 0


def _show_result(exit_code: int) -> None:
    if exit_code == 0:
        _write_status("Update handoff complete. This window will close shortly.")
        time.sleep(3)
        return

    messages = {
        2: "Could not connect to the current dashboard process.",
        3: "The prepared update file is missing.",
        4: "The update file is in an unexpected location.",
        5: "The update could not be applied. The previous version was restarted.",
        6: "The current dashboard did not close in time. The update was not applied.",
        7: "The dashboard could not be notified that the updater is ready.",
        8: "The updated dashboard could not start. The previous version was restarted.",
        9: "The dashboard port is invalid.",
        10: "The dashboard could not be restarted. See the update log for details.",
    }
    _write_status(messages.get(exit_code, "The update could not be completed. See the update log for details."))
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    _write_status(f"Update log: {local_app_data / 'Ofwat' / 'ValidationService' / 'update.log'}")
    if sys.stdin.isatty():
        input("Press Enter to close this window.")


def main(argv: list[str] | None = None) -> int:
    _set_console_icon()
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--downloaded", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--port", type=int)
    parser.add_argument("--ready-event")
    args = parser.parse_args(argv)
    try:
        exit_code = install_update(
            args.parent_pid,
            args.downloaded.resolve(),
            args.target.resolve(),
            args.port,
            args.ready_event,
        )
    except Exception as exc:
        _record_update_issue("Unexpected updater failure", exc)
        exit_code = 1
    _show_result(exit_code)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
