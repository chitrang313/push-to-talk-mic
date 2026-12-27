"""Remembers your choices and where the app keeps its files."""

import json
import logging
import os
import sys
from pathlib import Path

NAME = "Push-to-talk mic"
log = logging.getLogger(__name__)

if sys.platform == "win32":
    FOLDER = Path(os.environ.get("LOCALAPPDATA", Path.home())) / NAME
elif sys.platform == "darwin":
    FOLDER = Path.home() / "Library" / "Application Support" / NAME
else:
    FOLDER = Path.home() / ".config" / NAME


class Settings:
    # mic: the lasting key of yours. download: False after you cancelled it, so it does not start by itself again
    # words: names that Whisper should know. spoken: "new line" makes one. colour: of the app. sign: over other windows. stay: near the clock after you close the window
    DEFAULTS = {"language": "auto", "write": "same", "words": "", "spoken": True, "enter": False, "colour": "blue", "connect": "auto", "mic": "",
                "model": "medium", "download": True, "sign": True, "stay": False}  # fmt: skip

    def __init__(self, path=None):
        self.path = Path(path or FOLDER / "settings.json")
        self.values = dict(self.DEFAULTS)
        try:
            saved = json.loads(self.path.read_text("utf-8"))
            self.values.update({k: v for k, v in saved.items() if k in self.DEFAULTS})
        except (OSError, ValueError, AttributeError):
            pass  # the first start, or a damaged file: use the defaults

    def __getitem__(self, key):
        return self.values[key]

    def __setitem__(self, key, value):
        if self.values[key] == value:
            return
        self.values[key] = value
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = self.path.with_suffix(".new")
            new.write_text(json.dumps(self.values, indent=2), "utf-8")
            new.replace(self.path)  # never leaves a half-written file
        except OSError as error:  # a virus scanner may hold it. The choice works until the app is closed
            log.warning("settings not saved: %s", error)


# ---------- Open when the computer starts ----------
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_START = f'"{sys.executable}" --minimised'
_AGENT = Path.home() / "Library" / "LaunchAgents" / "io.github.push-to-talk-mic.plist"

# Only an installed app has a fixed place to start from.
can_autostart = getattr(sys, "frozen", False) and sys.platform in ("win32", "darwin")


def autostarts():
    if sys.platform == "darwin":
        return _AGENT.exists()
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            return winreg.QueryValueEx(key, NAME)[0] == _START
    except OSError:
        return False


def set_autostart(on):
    if sys.platform == "darwin":
        import plistlib

        if on:
            _AGENT.parent.mkdir(parents=True, exist_ok=True)
            job = {"Label": _AGENT.stem, "ProgramArguments": [sys.executable, "--minimised"], "RunAtLoad": True}
            _AGENT.write_bytes(plistlib.dumps(job))
        else:
            _AGENT.unlink(missing_ok=True)
        return
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
        if on:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, _START)
        elif autostarts():
            winreg.DeleteValue(key, NAME)
