# Windows desktop package

The Windows release contains `ValidationService.exe` and a small `ValidationServiceUpdater.exe` helper; there is no installer. Users download and run the dashboard executable once. A command window stays open while the dashboard runs; press Ctrl+C in it to stop the dashboard. On startup it checks the latest stable GitHub release in the background. If a newer release is available, a GOV.UK notification banner offers an optional download. During download it shows byte and percentage progress, then reports that the files are being verified and smoke-tested. Restart is offered only after both release assets pass the SHA-256 checks and the new dashboard passes its start-up check. The user chooses when to restart. An updater command window then shows progress while the helper waits for the dashboard to close, replaces the executable and starts the updated version on the same loopback port. The updated dashboard inherits this window and keeps it open. The browser polls the desktop update-status endpoint and refreshes only after the replacement process reports that it has restarted; if there is no open tab, a new browser tab opens. The banner warns that an update restart stops any validation in progress. Network or update errors do not block the current version.

Both executables use the GOV.UK rebranded crown icon. The updater sets its console window icon from the icon embedded in its executable, and the browser tab uses the same ICO from the shared GOV.UK document template. The updater sends synchronous Windows Shell rename notifications for the old executable moving to backup and the staged executable moving into place, so Explorer refreshes the displayed icon.

The launcher forces local mode, creates a process-local session secret, reserves a loopback socket on an available port, and passes that bound socket to Waitress. It sets the local Microsoft sign-in callback to the same port before importing the app, so authentication returns to the running desktop instance even when port `8050` is occupied. The launcher also uses a port-specific cookie name so separate local instances do not overwrite each other's cookies. No `.env` file or credentials are bundled. Local Microsoft sign-in can be enabled through the user's environment configuration; the local developer account remains available in local mode.

The updater downloads only from the Ofwat GitHub Releases endpoint over HTTPS, limits asset sizes, and checks each download against GitHub's published SHA-256 digest before making it available to install. The helper checks the application digest again, runs the updated executable's dashboard smoke check, and restores the previous executable if that check fails. Tagged releases are signed with Ofwat's Authenticode certificate by GitHub Actions. Signature verification inside the updater remains a separate follow-up; the current updater verifies transport integrity against GitHub release metadata.

## Build locally

Use a Windows Conda environment with the application dependencies installed:

```powershell
python -m pip install -r requirements.txt -r requirements-desktop.txt
.\scripts\build_windows_desktop.ps1 -Version "local"
```

The script builds the single-file PyInstaller dashboard executable, starts it in smoke-test mode, and checks the home page and Dash layout. Build the standard-library updater helper with:

```powershell
python -m PyInstaller --noconfirm --clean --onefile --console --icon assets/rebrand/images/favicon.ico --name ValidationServiceUpdater --distpath dist --workpath build/updater desktop_updater.py
```

The resulting `dist` directory contains both release files. A release must publish both assets for the in-app update check to offer it.

## Release through GitHub Actions

The cross-platform `Desktop release` workflow runs on a `v*` tag or by manual dispatch. Windows x64 builds the dashboard and updater executables; Linux x64 builds an AppImage; and Apple silicon macOS builds an unsigned `.app` archive. Manual runs create downloadable artifacts without publishing a release, and the Windows artifact is unsigned. See [the release pipeline guide](desktop-release-pipeline.md) for signing requirements and published asset names.

The executable is built for Windows x64. Users can save it anywhere and run it directly.
