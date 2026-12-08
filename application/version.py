"""Application version resolution for local runs and deployed images."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess


def get_application_version(repository_root: Path) -> str:
    """Return an explicit deployment version or the nearest Git tag description."""
    configured_version = os.getenv("APP_VERSION", "").strip()
    if configured_version:
        return configured_version

    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--always"],
            cwd=repository_root,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "development"

    return result.stdout.strip() or "development"
