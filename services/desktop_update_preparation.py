"""Verify a downloaded desktop build before making restart available."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

from application.desktop_updates import DownloadedUpdate


def prepare_desktop_update(downloaded: DownloadedUpdate, target_executable: str) -> None:
    """Check staged update files and smoke-test the dashboard before restart."""
    executable = Path(downloaded.application_path).resolve()
    target = Path(target_executable).resolve()
    updater = Path(downloaded.updater_path).resolve()
    if (
        executable.suffix.casefold() != ".exe"
        or target.suffix.casefold() != ".exe"
        or not executable.is_file()
        or not target.is_file()
        or executable.parent != target.parent
    ):
        raise RuntimeError("The downloaded dashboard is unavailable.")
    if updater.name.casefold() != "validationserviceupdater.exe" or not updater.is_file():
        raise RuntimeError("The verified update helper is unavailable.")
    options = {
        "cwd": str(executable.parent),
        "capture_output": True,
        "timeout": 60,
        "check": False,
    }
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run([str(executable), "--smoke-test"], **options)
    if result.returncode != 0:
        raise RuntimeError("The downloaded dashboard failed its start-up check.")
