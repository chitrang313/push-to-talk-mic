"""Starts the app."""

import argparse
import logging
import logging.handlers
import sys
import time
import wave
from pathlib import Path

import settings
import speech
from model import FIRST, MODELS


def write_log():
    """Notes for finding problems. What you say is never written down."""
    settings.FOLDER.mkdir(parents=True, exist_ok=True)
    file = logging.handlers.RotatingFileHandler(settings.FOLDER / "log.txt", maxBytes=300_000, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", handlers=[file])
    logging.getLogger("bleak").setLevel(logging.WARNING)


def only_one():
    """Two open apps would fight for the mic. Returns the lock, or None if the app is open already."""
    settings.FOLDER.mkdir(parents=True, exist_ok=True)
    lock = open(settings.FOLDER / "open.lock", "w")
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return lock


def check(sound_file, result_file):
    """For the build: does the packed app have all its parts, and does it turn speech into text?"""
    import core  # noqa: F401  (loads the USB, Bluetooth and keyboard parts)
    import window

    result = Path(result_file)
    try:
        test = window.Window(settings.Settings(), lambda tell: core.Core(settings.Settings(), tell))
        test.root.update()
        test.root.destroy()
        with wave.open(sound_file) as file:
            sound = file.readframes(file.getnframes())
        start = time.perf_counter()
        engine = speech.start_whisper(MODELS[FIRST].find(), "en")
        ready = time.perf_counter()
        text = speech.speech_only(engine.text(sound, "en"))
        done = time.perf_counter()
        engine.stop()
        result.write_text(
            f"{type(engine).__name__} {' '.join(getattr(engine, 'options', ()))} was ready after {ready - start:.1f} s, "
            f"and needed {done - ready:.1f} s for {len(sound) / 32000:.1f} s of speech:\n{text}\n", "utf-8")  # fmt: skip
        return 0
    except Exception as error:
        logging.exception("check failed")
        result.write_text(f"FAILED {error!r} {getattr(error, 'fix', '')}\n", "utf-8")
        return 1


def main():
    options = argparse.ArgumentParser(description="Push-to-talk mic: turns your voice into text at the cursor.")
    options.add_argument("--minimised", action="store_true", help="start without showing the window")
    options.add_argument("--check", nargs=2, metavar=("SOUND.wav", "RESULT.txt"), help="test the app and stop")
    options = options.parse_args()
    write_log()
    if options.check:
        return check(*options.check)

    from core import Core
    from keyboard import ask_permission
    from window import Window

    lock = only_one()
    if not lock:
        if sys.platform == "win32":
            import tray

            if tray.open_running():
                return 0
        from tkinter import Tk, messagebox

        Tk().withdraw()
        messagebox.showinfo(settings.NAME, "The app is open already. Look for it in the taskbar.")
        return 0
    ask_permission()
    choices = settings.Settings()
    Window(choices, lambda tell: Core(choices, tell)).run(options.minimised)
    return 0


if __name__ == "__main__":
    sys.exit(main())
