from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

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
            with (
                patch("services.windows_desktop_restart.os.name", "nt"),
                patch("services.windows_desktop_restart.sys.frozen", True, create=True),
                patch("services.windows_desktop_restart.subprocess.Popen") as start_helper,
                patch("services.windows_desktop_restart.Timer") as shutdown_timer,
            ):
                restart.request_restart(update, str(Path(directory) / "ValidationService.exe"))

            command = start_helper.call_args.args[0]
            port_position = command.index("--port")
            self.assertEqual(command[port_position + 1], "48231")
            self.assertNotIn("--sha256", command)
            shutdown_timer.assert_called_once_with(1.0, restart.shutdown_requested.set)


if __name__ == "__main__":
    unittest.main()
