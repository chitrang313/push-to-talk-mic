# Packs the app with everything it needs: python -m PyInstaller build/app.spec
# The speech program must be in app/engine first (see .github/workflows/build.yml).
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
NAME = "Push-to-talk mic"
VERSION = os.environ.get("APP_VERSION", "0.0.0")
ICON = str(ROOT / "build" / ("icon.ico" if sys.platform == "win32" else "icon.icns"))

parts = Analysis(
    [str(ROOT / "app" / "main.py")],
    pathex=[str(ROOT / "app")],
    binaries=[(str(file), "engine") for file in sorted((ROOT / "app" / "engine").iterdir())],
    hiddenimports=collect_submodules("winrt") if sys.platform == "win32" else [],
    excludes=["numpy", "PIL", "test", "unittest", "pydoc"],
)
program = EXE(PYZ(parts.pure), parts.scripts, exclude_binaries=True, name=NAME, icon=ICON, console=False, upx=False)
folder = COLLECT(program, parts.binaries, parts.datas, name=NAME, upx=False)
if sys.platform == "darwin":
    BUNDLE(
        folder,
        name=NAME + ".app",
        icon=ICON,
        version=VERSION,
        bundle_identifier="io.github.push-to-talk-mic",
        info_plist={
            "LSMinimumSystemVersion": "13.0",
            "NSBluetoothAlwaysUsageDescription": "The app gets your voice from the push-to-talk mic by Bluetooth.",
        },
    )
