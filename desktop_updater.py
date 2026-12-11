"""Small standard-library helper that replaces the dashboard after it exits."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install_update(
    parent_pid: int,
    downloaded: Path,
    target: Path,
    expected_sha256: str,
    port: int | None = None,
) -> int:
    import ctypes

    if port is not None and not 1 <= port <= 65535:
        return 9
    process = ctypes.windll.kernel32.OpenProcess(0x00100000, False, parent_pid)
    if not process:
        return 2
    try:
        wait_result = ctypes.windll.kernel32.WaitForSingleObject(process, 120_000)
    finally:
        ctypes.windll.kernel32.CloseHandle(process)
    if wait_result != 0:
        return 6

    if not downloaded.is_file() or _sha256(downloaded) != expected_sha256:
        return 3
    if target.suffix.casefold() != ".exe" or downloaded.parent != target.parent:
        return 4
    backup = target.with_name(f".{target.stem}.previous{target.suffix}")
    try:
        if backup.exists():
            backup.unlink()
        os.replace(target, backup)
        os.replace(downloaded, target)
        smoke_test = subprocess.run(
            [str(target), "--smoke-test"],
            cwd=str(target.parent),
            capture_output=True,
            timeout=60,
            check=False,
        )
        if smoke_test.returncode != 0:
            target.unlink(missing_ok=True)
            os.replace(backup, target)
            return 7
    except Exception:
        if backup.exists():
            target.unlink(missing_ok=True)
            os.replace(backup, target)
        return 5
    try:
        command = [str(target)]
        if port is not None:
            command.extend(["--port", str(port)])
        subprocess.Popen(command, cwd=str(target.parent), close_fds=True)
    except Exception:
        target.unlink(missing_ok=True)
        if backup.exists():
            os.replace(backup, target)
        return 8
    backup.unlink(missing_ok=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--parent-pid", type=int, required=True)
    parser.add_argument("--downloaded", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--port", type=int)
    args = parser.parse_args(argv)
    return install_update(args.parent_pid, args.downloaded.resolve(), args.target.resolve(), args.sha256, args.port)


if __name__ == "__main__":
    raise SystemExit(main())
