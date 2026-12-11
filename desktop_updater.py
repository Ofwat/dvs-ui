"""Small standard-library helper that replaces the dashboard after it exits."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


def _record_update_issue(message: str, error: Exception | None = None) -> None:
    """Write updater diagnostics without showing a console or traceback dialog."""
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


def install_update(
    parent_pid: int,
    downloaded: Path,
    target: Path,
    port: int | None = None,
) -> int:
    import ctypes

    if port is not None and not 1 <= port <= 65535:
        return 9
    try:
        process = ctypes.windll.kernel32.OpenProcess(0x00100000, False, parent_pid)
    except Exception as exc:
        _record_update_issue("Could not connect to the current dashboard process", exc)
        return 2
    if not process:
        _record_update_issue("Could not connect to the current dashboard process")
        return 2
    try:
        wait_result = ctypes.windll.kernel32.WaitForSingleObject(process, 120_000)
    finally:
        ctypes.windll.kernel32.CloseHandle(process)
    if wait_result != 0:
        _record_update_issue("The current dashboard did not stop before the restart timeout")
        return 6

    # The staged executable is SHA-256 checked and smoke-tested while the old
    # dashboard is running. Restart only checks that the staged path remains.
    if not downloaded.is_file():
        _record_update_issue("The prepared update executable is missing")
        return 3
    if target.suffix.casefold() != ".exe" or downloaded.parent != target.parent:
        _record_update_issue("The prepared update executable is in an unexpected location")
        return 4
    backup = target.with_name(f".{target.stem}.previous-{uuid4().hex}{target.suffix}")
    try:
        os.replace(target, backup)
        os.replace(downloaded, target)
    except OSError as exc:
        if backup.exists():
            try:
                os.replace(backup, target)
            except OSError as restore_error:
                _record_update_issue("Update replacement failed and the previous executable could not be restored", restore_error)
                return 10
        _record_update_issue("Could not replace the dashboard executable", exc)
        return 5
    try:
        command = [str(target)]
        if port is not None:
            command.extend(["--port", str(port)])
        command.append("--restarted")
        subprocess.Popen(command, cwd=str(target.parent), close_fds=True)
    except OSError as exc:
        try:
            os.replace(target, downloaded)
            os.replace(backup, target)
        except OSError as restore_error:
            _record_update_issue("Could not start the updated dashboard or restore the previous executable", restore_error)
            return 10
        _record_update_issue("Could not start the updated dashboard", exc)
        return 8
    try:
        backup.unlink(missing_ok=True)
    except OSError as exc:
        # The update is already running; a leftover uniquely named backup is safe.
        _record_update_issue("The update started but its previous executable could not be removed", exc)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--downloaded", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--port", type=int)
    args = parser.parse_args(argv)
    try:
        return install_update(args.parent_pid, args.downloaded.resolve(), args.target.resolve(), args.port)
    except Exception as exc:
        _record_update_issue("Unexpected updater failure", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
