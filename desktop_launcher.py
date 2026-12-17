"""Launch the Validation Service on loopback and open it in the default browser."""

from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import secrets
import socket
import sys
from threading import Event, Thread
import time
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser


LOGGER = logging.getLogger("validation_service.desktop")


def _resource_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent


def _launch_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _desktop_database_path(
    *,
    platform: str | None = None,
    environment: dict[str, str] | None = None,
    home: Path | None = None,
) -> Path:
    target_platform = platform or sys.platform
    environment = os.environ if environment is None else environment
    home_directory = Path(home) if home is not None else None

    if target_platform == "win32":
        configured_directory = environment.get("LOCALAPPDATA")
        if configured_directory:
            data_directory = Path(configured_directory)
        else:
            data_directory = (home_directory or Path.home()) / "AppData" / "Local"
    elif target_platform == "darwin":
        data_directory = (home_directory or Path.home()) / "Library" / "Application Support"
    else:
        configured_directory = environment.get("XDG_DATA_HOME")
        if configured_directory and Path(configured_directory).is_absolute():
            data_directory = Path(configured_directory)
        else:
            data_directory = (home_directory or Path.home()) / ".local" / "share"

    return data_directory / "Ofwat" / "ValidationService" / "validation_service.sqlite3"


def _configure_logging(*, smoke_test: bool = False) -> None:
    if not getattr(sys, "frozen", False):
        logging.basicConfig(level=logging.WARNING)
        return
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    log_directory = local_app_data / "Ofwat" / "ValidationService"
    log_directory.mkdir(parents=True, exist_ok=True)
    log_path = log_directory / ("desktop-smoke-test.log" if smoke_test else "desktop.log")
    if log_path.exists() and log_path.stat().st_size > 2 * 1024 * 1024:
        rotated_path = log_directory / "desktop.previous.log"
        rotated_path.unlink(missing_ok=True)
        log_path.replace(rotated_path)
    log_stream = log_path.open("a", encoding="utf-8", buffering=1)
    if smoke_test:
        sys.stdout = log_stream
        sys.stderr = log_stream
    logging.basicConfig(
        stream=log_stream,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )


def _configure_local_runtime(redirect_port: int | None = None) -> None:
    # The packaged desktop app is always local-mode. It must not inherit an
    # APP_ENV=production value from the shell it was launched from.
    os.environ["APP_ENV"] = "local"
    if not os.environ.get("DVS_DATABASE_PATH"):
        os.environ["DVS_DATABASE_PATH"] = str(_desktop_database_path())
    if redirect_port is not None:
        os.environ["ENTRA_REDIRECT_URI"] = f"http://localhost:{redirect_port}"
        os.environ["DVS_DESKTOP_PORT"] = str(redirect_port)
    os.environ.setdefault("DASH_SECRET_KEY", secrets.token_urlsafe(48))
    os.chdir(_launch_directory())
    version_file = _resource_directory() / "APP_VERSION.txt"
    if version_file.is_file():
        version = version_file.read_text(encoding="utf-8").strip()
        if version:
            os.environ["APP_VERSION"] = version


def _create_loopback_listener(port: int | None = None) -> socket.socket:
    """Reserve the desktop dashboard's port before configuring its auth URI."""
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("The dashboard port must be between 1 and 65535.")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", port or 0))
    except OSError:
        listener.close()
        raise
    return listener


def _wait_until_ready(url: str, timeout_seconds: float = 30) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
                last_error = RuntimeError(f"Dashboard returned HTTP {response.status}.")
        except (OSError, URLError) as exc:
            last_error = exc
        time.sleep(0.2)
    raise RuntimeError(f"Dashboard did not become ready at {url}.") from last_error


def _check_dashboard(url: str) -> None:
    with urlopen(url, timeout=5) as response:
        page = response.read().decode("utf-8", errors="replace")
        if response.status != 200 or "Validation Service" not in page:
            raise RuntimeError("Dashboard homepage smoke check failed.")
    with urlopen(f"{url.rstrip('/')}/_dash-layout", timeout=5) as response:
        if response.status != 200 or "main-content" not in response.read().decode("utf-8", errors="replace"):
            raise RuntimeError("Dashboard layout smoke check failed.")


def _wait_for_browser_probe(probe_seen: Event, timeout_seconds: float = 3.0) -> bool:
    return probe_seen.wait(timeout_seconds)


def _register_update_status_route(server, version: str, restarted: bool) -> None:
    from flask import jsonify

    @server.get("/_desktop-update/status")
    def desktop_update_status():
        response = jsonify(version=version, restarted=restarted)
        response.headers["Cache-Control"] = "no-store"
        return response


def _shutdown_validation_executor(application_module) -> None:
    validation = getattr(application_module, "basic_validation_api", None)
    shutdown = getattr(validation, "shutdown", None)
    if callable(shutdown):
        shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Validation Service locally.")
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--port", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--restarted", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args(argv)
    _configure_logging(smoke_test=arguments.smoke_test)
    if arguments.port is not None and not 1 <= arguments.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    listener = _create_loopback_listener(arguments.port)
    browser_probe_seen = None
    application_module = None
    server = None

    try:
        # Configure auth with the actual bound port before the app reads its
        # identity settings. Pass the same socket to Waitress to avoid a race.
        _configure_local_runtime(listener.getsockname()[1])

        # Import after freeze_support and local environment setup. This is important
        # for the Windows worker processes used by workbook validation.
        from waitress import create_server

        import app as application_module

        from flask import request

        if not arguments.smoke_test:
            _register_update_status_route(
                application_module.app.server,
                application_module.APP_VERSION,
                arguments.restarted,
            )
            if arguments.restarted:
                browser_probe_seen = Event()

            @application_module.app.server.before_request
            def record_reconnecting_browser():
                if request.path in {"/_dash-layout", "/_desktop-update/status"} and "update_probe" in request.args:
                    if browser_probe_seen is not None:
                        browser_probe_seen.set()
                    application_module._desktop_updates.confirm_restart_client_ready()

        server = create_server(application_module.app.server, sockets=[listener], threads=4)
        expected_redirect_uri = f"http://localhost:{server.effective_port}"
        if application_module.identity_settings.redirect_uri != expected_redirect_uri:
            raise RuntimeError("Microsoft sign-in callback does not match the desktop dashboard port.")
        application_module.app.server.config["SESSION_COOKIE_NAME"] = (
            f"validation_service_{server.effective_port}_session"
        )
        url = f"http://127.0.0.1:{server.effective_port}/"
        server_thread = Thread(target=server.run, name="validation-service-web", daemon=True)
        server_thread.start()

        _wait_until_ready(url)
        if arguments.smoke_test:
            _check_dashboard(url)
            LOGGER.info("Desktop update start-up check passed")
            return 0

        LOGGER.info("Validation Service dashboard is ready on port %s", server.effective_port)
        print(f"Validation Service is running at {url}", flush=True)
        print("Press Ctrl+C in this window to stop the dashboard.", flush=True)
        if arguments.restarted:
            if browser_probe_seen is None or not _wait_for_browser_probe(browser_probe_seen):
                if not webbrowser.open_new_tab(url):
                    LOGGER.warning("The browser did not open automatically")
        elif not webbrowser.open_new_tab(url):
            LOGGER.warning("The browser did not open automatically")
        while server_thread.is_alive() and not application_module._desktop_updates.should_shutdown():
            server_thread.join(timeout=0.25)
    except KeyboardInterrupt:
        LOGGER.info("Validation Service stopped by keyboard interrupt")
    except Exception:
        LOGGER.exception("Validation Service desktop launcher failed")
        return 1
    finally:
        if server is not None:
            server.close()
        listener.close()
        if application_module is not None:
            _shutdown_validation_executor(application_module)
    return 0


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    raise SystemExit(main())
