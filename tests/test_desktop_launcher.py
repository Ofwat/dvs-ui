from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import desktop_launcher
from services.identity.settings import IdentitySettings


class DesktopLauncherTests(unittest.TestCase):
    def test_desktop_packages_use_platform_specific_rebranded_icons(self):
        root = Path(__file__).resolve().parents[1]
        spec = root / "desktop_launcher.spec"
        workflow = root / ".github" / "workflows" / "desktop-release.yml"
        spec_source = spec.read_text(encoding="utf-8")
        workflow_source = workflow.read_text(encoding="utf-8")
        self.assertIn(
            'str(root / "assets" / "rebrand" / "images" / "favicon.ico")',
            spec_source,
        )
        self.assertIn('if sys.platform == "win32"', spec_source)
        self.assertIn('root / ".desktop-build" / "favicon.icns"', spec_source)
        self.assertIn("--icon assets/rebrand/images/favicon.ico", workflow_source)
        self.assertIn("ValidationService-windows-x64-unsigned", workflow_source)
        self.assertNotIn("sign-windows-release", workflow_source)
        self.assertIn("ValidationService-macos-arm64-unsigned.zip", workflow_source)
        self.assertNotIn("sign-macos-release", workflow_source)
        self.assertNotIn("xcrun notarytool", workflow_source)
        self.assertIn("console=True", spec_source)

    def test_restart_opens_a_browser_only_when_no_existing_tab_reconnects(self):
        probe_seen = Event()
        self.assertFalse(desktop_launcher._wait_for_browser_probe(probe_seen, 0.01))
        probe_seen.set()
        self.assertTrue(desktop_launcher._wait_for_browser_probe(probe_seen, 0.01))

    def test_desktop_update_status_route_reports_restarted_process_without_caching(self):
        from flask import Flask

        server = Flask(__name__)
        desktop_launcher._register_update_status_route(server, "v0.4.4", restarted=True)

        response = server.test_client().get("/_desktop-update/status?update_probe=123")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"version": "v0.4.4", "restarted": True})
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_launcher_can_reserve_the_requested_restart_port(self):
        with desktop_launcher._create_loopback_listener() as initial_listener:
            port = initial_listener.getsockname()[1]
        with desktop_launcher._create_loopback_listener(port) as restarted_listener:
            self.assertEqual(restarted_listener.getsockname(), ("127.0.0.1", port))

    def test_desktop_database_uses_persistent_platform_user_data_paths(self):
        home = Path("C:/Users/test-user")

        windows_path = desktop_launcher._desktop_database_path(
            platform="win32",
            environment={"LOCALAPPDATA": "C:/Users/test-user/AppData/Local"},
            home=home,
        )
        macos_path = desktop_launcher._desktop_database_path(platform="darwin", environment={}, home=home)
        linux_path = desktop_launcher._desktop_database_path(platform="linux", environment={}, home=home)

        self.assertEqual(
            windows_path,
            Path("C:/Users/test-user/AppData/Local/Ofwat/ValidationService/validation_service.sqlite3"),
        )
        self.assertEqual(
            macos_path,
            home / "Library" / "Application Support" / "Ofwat" / "ValidationService" / "validation_service.sqlite3",
        )
        self.assertEqual(
            linux_path,
            home / ".local" / "share" / "Ofwat" / "ValidationService" / "validation_service.sqlite3",
        )

    def test_launcher_preserves_an_explicit_database_path(self):
        launch_directory = Path.cwd()
        with tempfile.TemporaryDirectory() as resource_directory:
            with patch.dict(os.environ, {"DVS_DATABASE_PATH": "C:/data/custom.sqlite3"}, clear=True):
                with (
                    patch.object(desktop_launcher, "_launch_directory", return_value=launch_directory),
                    patch.object(desktop_launcher, "_resource_directory", return_value=Path(resource_directory)),
                ):
                    desktop_launcher._configure_local_runtime()

                self.assertEqual(os.environ["DVS_DATABASE_PATH"], "C:/data/custom.sqlite3")

    def test_dynamic_listener_port_is_used_for_local_microsoft_callback(self):
        launch_directory = Path.cwd()
        with tempfile.TemporaryDirectory() as resource_directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": "C:/Users/test-user/AppData/Local"}, clear=True):
                with (
                    patch.object(desktop_launcher, "_launch_directory", return_value=launch_directory),
                    patch.object(desktop_launcher, "_resource_directory", return_value=Path(resource_directory)),
                ):
                    listener = desktop_launcher._create_loopback_listener()
                    try:
                        host, port = listener.getsockname()
                        desktop_launcher._configure_local_runtime(port)

                        self.assertEqual(host, "127.0.0.1")
                        self.assertGreater(port, 0)
                        self.assertEqual(os.environ["APP_ENV"], "local")
                        self.assertEqual(os.environ["DVS_DESKTOP_PORT"], str(port))
                        self.assertEqual(
                            os.environ["ENTRA_REDIRECT_URI"],
                            f"http://localhost:{port}",
                        )
                        self.assertEqual(
                            os.environ["DVS_DATABASE_PATH"],
                            str(desktop_launcher._desktop_database_path()),
                        )
                        self.assertEqual(IdentitySettings.from_environment().redirect_uri, f"http://localhost:{port}")
                    finally:
                        listener.close()

    def test_launcher_passes_the_redirect_port_socket_to_waitress(self):
        calls = {}

        class FakeServer:
            effective_port = None

            def run(self):
                return None

            def close(self):
                return None

        def create_server(application, **options):
            calls["application"] = application
            calls["options"] = options
            server = FakeServer()
            calls["port"] = options["sockets"][0].getsockname()[1]
            calls["redirect_uri"] = os.environ["ENTRA_REDIRECT_URI"]
            server.effective_port = calls["port"]
            return server

        class FakeThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

            def is_alive(self):
                return False

        class FakeIdentitySettings:
            @property
            def redirect_uri(self):
                return os.environ.get("ENTRA_REDIRECT_URI", "")

        fake_app = SimpleNamespace(
            app=SimpleNamespace(server=SimpleNamespace(config={})),
            identity_settings=FakeIdentitySettings(),
            _desktop_updates=SimpleNamespace(should_shutdown=lambda: False),
            basic_validation_api=None,
        )
        fake_waitress = SimpleNamespace(create_server=create_server)
        launch_directory = Path.cwd()

        with tempfile.TemporaryDirectory() as resource_directory:
            with patch.dict(os.environ, {"LOCALAPPDATA": "C:/Users/test-user/AppData/Local"}, clear=True):
                with (
                    patch.object(desktop_launcher, "_launch_directory", return_value=launch_directory),
                    patch.object(desktop_launcher, "_resource_directory", return_value=Path(resource_directory)),
                    patch.object(desktop_launcher, "_wait_until_ready"),
                    patch.object(desktop_launcher, "_check_dashboard"),
                    patch.object(desktop_launcher, "Thread", FakeThread),
                    patch.dict(sys.modules, {"waitress": fake_waitress, "app": fake_app}),
                ):
                    result = desktop_launcher.main(["--smoke-test"])

        self.assertEqual(result, 0)
        self.assertEqual(calls["options"]["threads"], 4)
        self.assertEqual(calls["redirect_uri"], f"http://localhost:{calls['port']}")
        self.assertEqual(
            fake_app.app.server.config["SESSION_COOKIE_NAME"],
            f"validation_service_{calls['port']}_session",
        )


if __name__ == "__main__":
    unittest.main()
