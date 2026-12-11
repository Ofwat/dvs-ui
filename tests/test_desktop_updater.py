from __future__ import annotations

import ctypes
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from desktop_updater import install_update


class DesktopUpdaterTests(unittest.TestCase):
    def test_restart_helper_only_waits_swaps_and_starts_same_port_without_smoke_test(self):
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
                patch.object(ctypes, "windll", SimpleNamespace(kernel32=kernel), create=True),
                patch("desktop_updater.subprocess.Popen") as start_application,
            ):
                result = install_update(42, downloaded, target, port=48231)

            self.assertEqual(result, 0)
            self.assertEqual(target.read_bytes(), b"prepared application")
            command = start_application.call_args.args[0]
            self.assertEqual(command, [str(target), "--port", "48231", "--restarted"])


if __name__ == "__main__":
    unittest.main()
