# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from importlib.util import find_spec
import sys
from PyInstaller.utils.hooks import collect_data_files


root = Path(SPECPATH)
release_version = root / ".desktop-build" / "APP_VERSION.txt"
if not release_version.is_file():
    raise FileNotFoundError("Build version metadata is missing. Use scripts/build_windows_desktop.ps1.")

datas = [(str(root / "assets"), "assets"), (str(release_version), ".")]
binaries = []
hiddenimports = [
    "example_dqchecks",
    "yaml",
    "dash_svg._imports_",
    "dataprepkit.validation",
]

government_package = Path(find_spec("gov_uk_dashboards").origin).parent
datas.append((str(government_package / "template.html"), "gov_uk_dashboards"))
datas += collect_data_files("dash_svg")

analysis = Analysis(
    [str(root / "desktop_launcher.py")],
    pathex=[str(root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
if sys.platform == "darwin":
    executable = EXE(
        pyz,
        analysis.scripts,
        [],
        exclude_binaries=True,
        name="ValidationService",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        icon=str(root / ".desktop-build" / "favicon.icns"),
    )
    collection = COLLECT(
        executable,
        analysis.binaries,
        analysis.datas,
        strip=False,
        upx=False,
        name="ValidationService",
    )
    application = BUNDLE(
        collection,
        name="ValidationService.app",
        icon=str(root / ".desktop-build" / "favicon.icns"),
        bundle_identifier="uk.gov.ofwat.validationservice",
    )
else:
    executable = EXE(
        pyz,
        analysis.scripts,
        analysis.binaries,
        analysis.datas,
        [],
        name="ValidationService",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=True,
        disable_windowed_traceback=False,
        icon=(
            str(root / "assets" / "rebrand" / "images" / "favicon.ico")
            if sys.platform == "win32"
            else None
        ),
    )
