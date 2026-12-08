from __future__ import annotations

import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from application.version import get_application_version


class ApplicationVersionTests(unittest.TestCase):
    def test_explicit_app_version_takes_precedence(self):
        with patch.dict(os.environ, {"APP_VERSION": "release-2.4.0"}):
            with patch("application.version.subprocess.run") as run:
                self.assertEqual(get_application_version(Path.cwd()), "release-2.4.0")
        run.assert_not_called()

    def test_git_tag_description_is_used_when_no_version_is_configured(self):
        with patch.dict(os.environ, {"APP_VERSION": ""}):
            with patch(
                "application.version.subprocess.run",
                return_value=type("Result", (), {"stdout": "v1.2.0-2-gabc123\n"})(),
            ) as run:
                version = get_application_version(Path("/service"))

        self.assertEqual(version, "v1.2.0-2-gabc123")
        run.assert_called_once_with(
            ["git", "describe", "--tags", "--always"],
            cwd=Path("/service"),
            check=True,
            capture_output=True,
            text=True,
        )

    def test_missing_git_metadata_has_a_plain_local_fallback(self):
        with patch.dict(os.environ, {"APP_VERSION": ""}):
            with patch(
                "application.version.subprocess.run",
                side_effect=FileNotFoundError("git is unavailable"),
            ):
                self.assertEqual(get_application_version(Path("/service")), "development")


if __name__ == "__main__":
    unittest.main()
