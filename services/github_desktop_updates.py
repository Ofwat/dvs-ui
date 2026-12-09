"""GitHub Releases adapter for the Windows desktop updater."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from application.desktop_updates import DesktopUpdate, DownloadedUpdate, ReleaseAsset


_LATEST_RELEASE_URL = "https://api.github.com/repos/Ofwat/dvs-ui/releases/latest"
_TAG_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_MAX_APPLICATION_SIZE = 250 * 1024 * 1024
_MAX_UPDATER_SIZE = 50 * 1024 * 1024
_CHUNK_SIZE = 1024 * 1024


def _target_executable(path: str) -> Path:
    target = Path(path).resolve()
    if target.suffix.casefold() != ".exe" or not target.is_file():
        raise ValueError("The current application must be an existing Windows executable.")
    return target


def _version_tuple(value: str) -> tuple[int, int, int] | None:
    match = _TAG_PATTERN.fullmatch(value.strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def _asset(payload: dict, name: str, maximum_size: int) -> ReleaseAsset:
    matches = [item for item in payload.get("assets", []) if item.get("name") == name]
    if len(matches) != 1:
        raise ValueError(f"The latest release must contain exactly one {name} asset.")
    item = matches[0]
    digest = item.get("digest", "")
    if not isinstance(digest, str) or not digest.startswith("sha256:"):
        raise ValueError(f"The {name} release asset does not have a SHA-256 digest.")
    digest = digest.removeprefix("sha256:").casefold()
    size = item.get("size")
    url = item.get("browser_download_url")
    if not isinstance(size, int) or not 0 < size <= maximum_size:
        raise ValueError(f"The {name} release asset has an invalid size.")
    if not _SHA256_PATTERN.fullmatch(digest):
        raise ValueError(f"The {name} release asset has an invalid SHA-256 digest.")
    if not isinstance(url, str):
        raise ValueError(f"The {name} release asset does not have a download URL.")
    parsed = urlparse(url)
    tag = payload.get("tag_name")
    expected_path = f"/Ofwat/dvs-ui/releases/download/{tag}/{name}"
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.path != expected_path
    ):
        raise ValueError(f"The {name} release asset is not hosted by the expected repository.")
    return ReleaseAsset(name=name, url=url, size=size, sha256=digest)


class GitHubDesktopUpdateService:
    """Read stable release metadata and download hash-verified update assets."""

    def __init__(self, *, opener=urlopen, timeout_seconds: int = 8) -> None:
        self._opener = opener
        self._timeout = timeout_seconds

    def latest_update(self, current_version: str) -> DesktopUpdate | None:
        current = _version_tuple(current_version)
        if current is None:
            return None
        request = Request(
            _LATEST_RELEASE_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "Ofwat-Validation-Service-Updater",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with self._opener(request, timeout=self._timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if payload.get("draft") or payload.get("prerelease"):
            return None
        version = payload.get("tag_name")
        candidate = _version_tuple(version) if isinstance(version, str) else None
        if candidate is None or candidate <= current:
            return None
        return DesktopUpdate(
            version=version if version.startswith("v") else f"v{version}",
            application=_asset(payload, "ValidationService.exe", _MAX_APPLICATION_SIZE),
            updater=_asset(payload, "ValidationServiceUpdater.exe", _MAX_UPDATER_SIZE),
        )

    def download(
        self,
        update: DesktopUpdate,
        target_executable: str,
        progress: Callable[[int, int], None],
    ) -> DownloadedUpdate:
        target = _target_executable(target_executable)
        target_directory = target.parent
        if not target_directory.is_dir():
            raise ValueError("The folder containing the application is unavailable.")

        local_app_data = Path(
            os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        ).resolve()
        updater_directory = local_app_data / "Ofwat" / "ValidationService" / "updates" / update.version
        updater_directory.mkdir(parents=True, exist_ok=True)
        application_path = target_directory / f".{target.stem}-{update.version}-update.exe"
        updater_path = updater_directory / update.updater.name
        combined_size = update.application.size + update.updater.size
        downloaded_before = 0

        def fetch(asset: ReleaseAsset, destination: Path, base: int) -> None:
            nonlocal downloaded_before
            temporary_path = None
            digest = hashlib.sha256()
            downloaded = 0
            request = Request(
                asset.url,
                headers={
                    "Accept": "application/octet-stream",
                    "User-Agent": "Ofwat-Validation-Service-Updater",
                },
            )
            try:
                with self._opener(request, timeout=30) as response:
                    final_host = urlparse(response.geturl()).hostname or ""
                    if final_host != "github.com" and not final_host.endswith(".githubusercontent.com"):
                        raise ValueError("The update download redirected to an unexpected host.")
                    with tempfile.NamedTemporaryFile(
                        mode="wb",
                        prefix=".validation-service-download-",
                        suffix=".part",
                        dir=destination.parent,
                        delete=False,
                    ) as temporary:
                        temporary_path = Path(temporary.name)
                        while chunk := response.read(_CHUNK_SIZE):
                            downloaded += len(chunk)
                            if downloaded > asset.size:
                                raise ValueError("The update download is larger than expected.")
                            digest.update(chunk)
                            temporary.write(chunk)
                            progress(base + downloaded, combined_size)
                if downloaded != asset.size or digest.hexdigest() != asset.sha256:
                    raise ValueError("The update file did not match GitHub's published SHA-256 digest.")
                os.replace(temporary_path, destination)
                downloaded_before = base + downloaded
            except Exception:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
                raise

        try:
            fetch(update.application, application_path, 0)
            fetch(update.updater, updater_path, downloaded_before)
        except Exception:
            application_path.unlink(missing_ok=True)
            updater_path.unlink(missing_ok=True)
            raise
        return DownloadedUpdate(
            application_path=str(application_path),
            application_sha256=update.application.sha256,
            updater_path=str(updater_path),
        )
