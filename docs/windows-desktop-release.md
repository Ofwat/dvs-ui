# Windows desktop package

The Windows release is one self-contained `ValidationService.exe`; there is no installer or accompanying package folder. The user runs the executable; the launcher starts a Waitress server on loopback, waits for the dashboard to answer, and opens the default browser. The console window remains open while the service runs. Closing it or pressing Ctrl+C stops the server.

The launcher forces local mode, creates a process-local session secret, binds only to `127.0.0.1` on an available port, and uses a port-specific cookie name so separate local instances do not overwrite each other's cookies. No `.env` file or credentials are bundled. Local Microsoft sign-in can be enabled through the user's environment configuration; the local developer account remains available in local mode.

## Build locally

Use a Windows Conda environment with the application dependencies installed:

```powershell
python -m pip install -r requirements.txt -r requirements-desktop.txt
.\scripts\build_windows_desktop.ps1 -Version "local"
```

The script builds the single-file PyInstaller executable, starts it in smoke-test mode, and checks the home page and Dash layout. The resulting `dist/ValidationService.exe` contains the runtime version metadata.

## Release through GitHub Actions

The `Windows desktop release` workflow runs on a `v*` tag or by manual dispatch. It installs the pinned packaging dependencies, runs the unit suite, builds and smoke-tests the executable on Windows x64, then uploads the EXE as a workflow artifact. A pushed version tag also publishes the EXE as a GitHub Release asset. Manual runs create a downloadable artifact without publishing a release.

The executable is built for Windows x64. Users can save it anywhere and run it directly.
