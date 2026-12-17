# Desktop release pipeline

The `Desktop release` workflow builds and smoke-tests desktop packages on their native runners. A version tag such as `v0.5.0` starts all three builds. The release is published only after all builds succeed.

| Platform | Release assets | Signing |
| --- | --- | --- |
| Windows x64 | `ValidationService.exe`, `ValidationServiceUpdater.exe` | Both executables are Authenticode signed and verified. |
| Linux x64 | `ValidationService-linux-x64.AppImage` | The AppImage is built on Ubuntu 22.04. The packaging tool and runtime are checked against SHA-256 digests published by their GitHub releases. |
| macOS Apple silicon | `ValidationService-macos-arm64-unsigned.zip` containing `ValidationService.app` | Unsigned and not notarized. Gatekeeper may warn or block launch; users may need to approve it in macOS settings. |

The Windows updater continues to use the fixed `ValidationService.exe` and `ValidationServiceUpdater.exe` asset names. Linux and macOS packages are additional release assets; they do not use the Windows updater.

Packaged desktop builds keep submission configuration and activity logs in a persistent per-user SQLite database: `%LOCALAPPDATA%/Ofwat/ValidationService/validation_service.sqlite3` on Windows, `~/Library/Application Support/Ofwat/ValidationService/validation_service.sqlite3` on macOS, and `$XDG_DATA_HOME/Ofwat/ValidationService/validation_service.sqlite3` on Linux (or `~/.local/share` when `XDG_DATA_HOME` is unset). An explicit `DVS_DATABASE_PATH` setting takes precedence.

## Configure Windows signing secrets

Create the GitHub Actions environment named `desktop-signing` and add these environment secrets before pushing a release tag. Windows signing runs only for version tags and can use the environment's required-reviewer protection rules. macOS releases are currently unsigned and need no Apple credentials.

| Secret | Contents |
| --- | --- |
| `WINDOWS_SIGNING_PFX_BASE64` | Base64 encoded Authenticode PFX certificate. |
| `WINDOWS_SIGNING_PFX_PASSWORD` | Password for that PFX. |
The Windows signing step runs only for pushed version tags. If either required secret is missing, Windows signing fails and the release is not published. A manual workflow run produces unsigned Windows and macOS artifacts for packaging checks; it does not publish a GitHub release.

The macOS package targets Apple silicon (`arm64`) and is built on an Apple silicon GitHub-hosted runner. Because it is unsigned and not notarized, macOS may show a security warning or prevent opening it by default. Users may need to approve the app in Privacy & Security settings, subject to their device's security policy. For routine distribution, switch to Developer ID signing and notarization.

On Linux, AppImage launch may require the system's FUSE 2 compatibility package. If FUSE is unavailable, users can start the image with `APPIMAGE_EXTRACT_AND_RUN=1`.

## Local build

Windows local builds are described in [the Windows desktop package guide](windows-desktop-release.md#build-locally). Linux AppImage builds use `scripts/build_linux_appimage.sh VERSION` on an x64 Linux host with Python 3.12 and the desktop requirements installed. macOS packaging runs on macOS because PyInstaller is platform-specific.
