from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from application.desktop_updates import (
    DesktopUpdate,
    DesktopUpdateApplication,
    DownloadedUpdate,
    ReleaseAsset,
)
from components.validation_service import build_action_group, build_primary_button, build_update_banner
from services.github_desktop_updates import _asset, _version_tuple
from services.local_desktop_update_jobs import LocalDesktopUpdateJobs
from services.desktop_update_preparation import prepare_desktop_update
import app as dashboard_app


class FakeGateway:
    def __init__(self):
        asset = ReleaseAsset("ValidationService.exe", "https://github.com/Ofwat/dvs-ui/releases/download/v2.0.0/ValidationService.exe", 5, "a" * 64)
        helper = ReleaseAsset("ValidationServiceUpdater.exe", "https://github.com/Ofwat/dvs-ui/releases/download/v2.0.0/ValidationServiceUpdater.exe", 4, "b" * 64)
        self.update = DesktopUpdate("v2.0.0", asset, helper)
        self.download_calls = []

    def latest_update(self, current_version):
        return self.update if current_version == "v1.0.0" else None

    def download(self, update, target_executable, progress):
        self.download_calls.append((update, target_executable))
        progress(9, 9)
        return DownloadedUpdate("C:/app/.update.exe", "a" * 64, "C:/updates/helper.exe")


class FakeJobs:
    def __init__(self):
        self.started = None
        self.downloaded = None

    def start(self, update, target_executable, download, prepare):
        self.started = (update, target_executable, download, prepare)
        return "opaque-job-id"

    def poll(self, job_id):
        return {"status": "ready"}

    def result(self, job_id):
        return self.downloaded


class FakeRestart:
    def __init__(self):
        self.request = None
        self.shutdown = False
        self.client_ready = False

    def request_restart(self, update, target_executable):
        self.request = (update, target_executable)

    def is_shutdown_requested(self):
        return self.shutdown

    def confirm_client_ready(self):
        self.client_ready = True


class DesktopUpdateApplicationTests(unittest.TestCase):
    def setUp(self):
        self.gateway = FakeGateway()
        self.jobs = FakeJobs()
        self.restart = FakeRestart()
        self.application = DesktopUpdateApplication(
            self.gateway, self.jobs, self.restart, "v1.0.0", "C:/app/ValidationService.exe", True
        )

    def test_download_requires_a_successful_update_check(self):
        with self.assertRaises(RuntimeError):
            self.application.start_download()

    def test_check_download_and_install_cross_through_ports(self):
        checked = self.application.check_for_update()
        self.assertEqual(checked["version"], "v2.0.0")
        job_id = self.application.start_download()
        self.assertEqual(job_id, "opaque-job-id")
        self.assertEqual(self.jobs.started[0], self.gateway.update)
        self.assertEqual(self.jobs.started[1], "C:/app/ValidationService.exe")
        self.assertTrue(callable(self.jobs.started[3]))

        downloaded = DownloadedUpdate("C:/app/.update.exe", "a" * 64, "C:/updates/helper.exe")
        self.jobs.downloaded = downloaded
        self.application.install(job_id)
        self.assertEqual(self.restart.request, (downloaded, "C:/app/ValidationService.exe"))
        self.application.confirm_restart_client_ready()
        self.assertTrue(self.restart.client_ready)
        with self.assertRaisesRegex(RuntimeError, "already been requested"):
            self.application.install(job_id)
        self.assertFalse(self.application.should_shutdown())
        self.restart.shutdown = True
        self.assertTrue(self.application.should_shutdown())

    def test_repeated_download_action_does_not_start_a_second_job(self):
        self.application.check_for_update()
        self.application.start_download()

        with self.assertRaisesRegex(RuntimeError, "already started"):
            self.application.start_download()

    def test_disabled_update_check_does_not_call_gateway(self):
        self.application.enabled = False
        self.assertIsNone(self.application.check_for_update())


class GitHubReleaseMetadataTests(unittest.TestCase):
    def test_semver_tags_are_compared_as_integer_parts(self):
        self.assertEqual(_version_tuple("v1.12.3"), (1, 12, 3))
        self.assertIsNone(_version_tuple("build-abcdef"))

    def test_release_asset_requires_expected_https_repository_url_and_digest(self):
        asset = _asset(
            {
                "tag_name": "v1.2.3",
                "assets": [{
                    "name": "ValidationService.exe",
                    "digest": "sha256:" + "a" * 64,
                    "size": 100,
                    "browser_download_url": "https://github.com/Ofwat/dvs-ui/releases/download/v1.2.3/ValidationService.exe",
                }]
            },
            "ValidationService.exe",
            1000,
        )
        self.assertEqual(asset.sha256, "a" * 64)
        with self.assertRaises(ValueError):
            _asset(
                {"tag_name": "v1.2.3", "assets": [{
                    "name": "ValidationService.exe",
                    "digest": "sha256:" + "a" * 64,
                    "size": 100,
                    "browser_download_url": "https://example.com/ValidationService.exe",
                }]},
                "ValidationService.exe",
                1000,
            )


class DesktopUpdateComponentTests(unittest.TestCase):
    def test_download_progress_shows_the_percentage_once(self):
        class EnabledUpdates:
            enabled = True

            @staticmethod
            def start_download():
                return "job-123"

        with (
            patch.object(dashboard_app, "ctx", SimpleNamespace(triggered_id="desktop-update-action")),
            patch.object(dashboard_app, "_desktop_updates", EnabledUpdates()),
            patch.object(
                dashboard_app,
                "_desktop_download_state",
                return_value={
                    "status": "downloading",
                    "job_id": "job-123",
                    "version": "v2.0.0",
                    "downloaded": 10 * 1024 * 1024,
                    "total": 99 * 1024 * 1024,
                },
            ),
        ):
            banner, state = dashboard_app.render_desktop_update(
                0,
                {"action": "download"},
                {"status": "available", "version": "v2.0.0"},
            )

        self.assertEqual(state["status"], "downloading")
        message = banner.children[1].children[0].children
        progress_label = banner.children[1].children[1].children[0].children[0].children
        self.assertEqual(message, "10.0 MB of 99.0 MB downloaded. You can continue using the dashboard.")
        self.assertEqual(progress_label, "Download progress")

    def test_preparation_progress_is_mapped_before_restart_is_available(self):
        class PreparingUpdates:
            @staticmethod
            def poll_download(_job_id):
                return {"status": "preparing", "stage": "preparation", "downloaded": 9, "total": 9}

        with patch.object(dashboard_app, "_desktop_updates", PreparingUpdates()):
            state = dashboard_app._desktop_download_state("job-123", "v2.0.0")

        self.assertEqual(state["status"], "preparing")

    def test_preparer_runs_the_staged_build_smoke_test(self):
        update = DownloadedUpdate(
            "C:/app/.update.exe", "a" * 64, "C:/updates/ValidationServiceUpdater.exe"
        )
        with (
            patch("services.desktop_update_preparation.Path.is_file", return_value=True),
            patch("services.desktop_update_preparation.subprocess.run") as run,
        ):
            run.return_value.returncode = 0
            prepare_desktop_update(update, "C:/app/ValidationService.exe")

        self.assertEqual(run.call_args.args[0], ["C:\\app\\.update.exe", "--smoke-test"])
        self.assertEqual(run.call_args.kwargs["timeout"], 60)

    def test_local_job_marks_ready_only_after_preparation_completes(self):
        class ImmediateFuture:
            def __init__(self, value):
                self.value = value

            def result(self):
                return self.value

            def add_done_callback(self, callback):
                callback(self)

        class ImmediateExecutor:
            def submit(self, work):
                return ImmediateFuture(work())

        jobs = LocalDesktopUpdateJobs()
        jobs._executor.shutdown(wait=False)
        jobs._executor = ImmediateExecutor()
        downloaded = DownloadedUpdate("C:/app/.update.exe", "a" * 64, "C:/updates/helper.exe")
        prepared = []
        order = []
        job_id = jobs.start(
            FakeGateway().update,
            "C:/app/ValidationService.exe",
            lambda *_args: (order.append("download"), downloaded)[1],
            lambda result: (order.append("prepare"), prepared.append(result)),
        )

        self.assertEqual(prepared, [downloaded])
        self.assertEqual(order, ["download", "prepare"])
        self.assertEqual(jobs.poll(job_id)["status"], "ready")

    def test_local_job_failure_during_preparation_never_marks_update_ready(self):
        class ImmediateFuture:
            def __init__(self, work):
                self.error = None
                try:
                    self.value = work()
                except Exception as exc:
                    self.error = exc

            def result(self):
                if self.error:
                    raise self.error
                return self.value

            def add_done_callback(self, callback):
                callback(self)

        class ImmediateExecutor:
            def submit(self, work):
                return ImmediateFuture(work)

        jobs = LocalDesktopUpdateJobs()
        jobs._executor.shutdown(wait=False)
        jobs._executor = ImmediateExecutor()
        job_id = jobs.start(
            FakeGateway().update,
            "C:/app/ValidationService.exe",
            lambda *_args: DownloadedUpdate("C:/app/.update.exe", "a" * 64, "C:/updates/helper.exe"),
            lambda _downloaded: (_ for _ in ()).throw(RuntimeError("smoke test failed")),
        )

        progress = jobs.poll(job_id)
        self.assertEqual(progress["status"], "failed")
        self.assertEqual(progress["stage"], "preparation")

    def test_download_failure_keeps_version_for_a_retry_and_restart(self):
        class FailedDownload:
            @staticmethod
            def poll_download(_job_id):
                return {"status": "failed", "message": "The connection was interrupted."}

        with patch.object(dashboard_app, "_desktop_updates", FailedDownload()):
            state = dashboard_app._desktop_download_state("job-123", "v2.0.0")

        self.assertEqual(state["status"], "failed")
        self.assertEqual(state["job_id"], "job-123")
        self.assertEqual(state["version"], "v2.0.0")

    def test_update_notice_uses_shared_govuk_notification_region(self):
        banner = build_update_banner(
            "Update available",
            "Version 2.0.0 is available.",
            build_action_group([build_primary_button("Download update", element_id="update-download")]),
        )
        self.assertEqual(banner.className, "govuk-notification-banner")
        self.assertEqual(banner.role, "region")
        self.assertEqual(banner.children[0].className, "govuk-notification-banner__title")
        self.assertEqual(banner.children[1].children[1].className, "app-action-group")
        self.assertEqual(banner.children[1].children[1].children[0].id, "update-download")

    def test_update_banner_exposes_restart_state_for_the_reconnect_script(self):
        banner = build_update_banner(
            "Restarting the dashboard",
            "The page will reload when the update is ready.",
            [],
            status="restarting",
            version="v2.0.0",
        )
        self.assertEqual(banner.to_plotly_json()["props"]["data-update-status"], "restarting")
        self.assertEqual(banner.to_plotly_json()["props"]["data-update-version"], "v2.0.0")

    def test_restart_message_explains_wait_and_browser_reconnect(self):
        self.assertIn("updater window", dashboard_app.DESKTOP_RESTART_MESSAGE)
        self.assertIn("browser tab will refresh", dashboard_app.DESKTOP_RESTART_MESSAGE)
        self.assertIn("a new one will open", dashboard_app.DESKTOP_RESTART_MESSAGE)

    def test_reconnect_script_waits_for_restarted_dashboard_status(self):
        script = (
            Path(__file__).resolve().parents[1]
            / "assets"
            / "javascripts"
            / "desktop-update-reconnect.js"
        ).read_text(encoding="utf-8")
        self.assertIn('"/_desktop-update/status"', script)
        self.assertIn("dashboard.restarted === true", script)
        self.assertIn("window.location.replace(window.location.href)", script)

    def test_update_check_callback_has_only_always_present_inputs(self):
        callback = dashboard_app.app.callback_map[
            "..desktop-update-slot.children...desktop-update-state.data.."
        ]
        callback_inputs = {dependency["id"] for dependency in callback["inputs"]}
        self.assertEqual(callback_inputs, {"desktop-update-tick", "desktop-update-action"})

    def test_dynamic_update_action_inputs_are_optional(self):
        callback = dashboard_app.app.callback_map["desktop-update-action.data"]
        self.assertTrue(all(item.get("allow_optional") for item in callback["inputs"]))


if __name__ == "__main__":
    unittest.main()
