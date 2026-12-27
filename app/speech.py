"""Turns sound into text with Whisper, on this computer only."""

import hashlib
import http.client
import json
import logging
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from array import array
from pathlib import Path

from link import RATE
from problem import Problem
from settings import FOLDER

log = logging.getLogger(__name__)

MODEL = "ggml-large-v3-turbo-q5_0.bin"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/" + MODEL
NO_WHISPER = "The speech program did not work"
NO_DOWNLOAD = "The speech model could not be downloaded"
MODEL_SHA256 = "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"
MODEL_SIZE = 574_041_195

SHORTEST = 0.3  # seconds
QUIET_DB = -46  # anything quieter than this has no speech in it
STEADY_DB = 8  # speech goes up and down by 15 dB and more, a fan or an empty room by less than 5
# Whisper normally works through 30 seconds, however short you talk. Less gives the same words sooner. But with only
# 5 seconds more than your speech it makes more mistakes in Hindi, and with less than 10 in all it writes "Yes. Yes."
SPARE_SECONDS, LEAST_SECONDS = 9, 15
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))  # where a packed app keeps its parts
HIDDEN = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


# ---------- Sound ----------
def loudness(sound):
    """How loud each 50 ms is, in dB. 0 is the maximum."""
    samples = array("h", sound)
    parts = (samples[i : i + 800] for i in range(0, len(samples), 800))
    return [10 * math.log10(max(1, sum(s * s for s in part) / len(part)) / 32768**2) for part in parts]


def has_speech(sound):
    """Whisper invents sentences when it gets only noise, so noise must not reach it."""
    if len(sound) < RATE * 2 * SHORTEST:
        return False
    levels = sorted(loudness(sound))
    return levels[-1] >= QUIET_DB and levels[-1] - levels[len(levels) // 10] >= STEADY_DB


def speech_only(text):
    """Nothing, if Whisper only heard noise. Then it writes "." or notes like *wind* or [Music]."""
    text = " ".join(text.split())
    without_notes = re.sub(r"\*[^*]*\*|\[[^\]]*\]|\([^)]*\)", "", text)
    return text if any(c.isalnum() for c in without_notes) else ""


def wav(sound):
    head = struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 36 + len(sound), b"WAVEfmt ", 16, 1, 1, RATE, RATE * 2, 2, 16, b"data", len(sound))
    return head + sound


# ---------- The model ----------
def find_model(folder=FOLDER):
    """Where the model is, or None if it still has to be downloaded."""
    override = os.environ.get("PTT_MODEL")
    for path in filter(None, (override, folder / MODEL, Path(__file__).parent / "models" / MODEL)):
        if Path(path).exists():
            return Path(path)
    return None


def _is_model(path, sha256):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == sha256


def _other_copies():
    """Where the same file often is already: from another speech program, or downloaded by hand."""
    hub = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"
    yield from hub.glob("models--ggerganov--whisper.cpp/snapshots/*/" + MODEL)
    if sys.platform == "win32":  # a Mac would first ask you for permission to look there
        yield from (Path.home() / "Downloads").glob(MODEL.replace(".bin", "*.bin"))


def reuse_model(folder=FOLDER, copies=_other_copies, size=MODEL_SIZE, sha256=MODEL_SHA256):
    """Saves the download if this computer has the model already. The other file stays as it is."""
    new = folder / (MODEL + ".new")
    for path in copies():
        try:
            if path.stat().st_size != size or not _is_model(path, sha256):
                continue
            folder.mkdir(parents=True, exist_ok=True)
            new.unlink(missing_ok=True)
            try:
                os.link(path.resolve(), new)  # both names share one file, so it takes no extra space
            except OSError:  # on another disk
                shutil.copyfile(path, new)
            new.replace(folder / MODEL)
            (folder / (MODEL + ".part")).unlink(missing_ok=True)
            log.info("took the speech model from %s", path.parent.name)
            return folder / MODEL
        except OSError as error:
            log.info("cannot take the speech model from there: %s", type(error).__name__)
            new.unlink(missing_ok=True)
    return None


def part_here(folder=FOLDER, size=MODEL_SIZE):
    """How much of the model an unfinished download has left, 0 to 1."""
    part = folder / (MODEL + ".part")
    return min(1.0, part.stat().st_size / size) if part.exists() else 0.0


def download_model(progress, go_on=lambda: True, folder=FOLDER, url=MODEL_URL, sha256=MODEL_SHA256):
    """Gets the model once. Carries on where it stopped, after a break or another day.

    Gives None if go_on() says no. What has arrived by then is kept.
    """
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / (MODEL + ".part")
    tries = 0
    while tries < 6:
        if not go_on():
            return None
        have = started = part.stat().st_size if part.exists() else 0
        request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                if answer.status != 206:
                    have = 0  # the server starts from the beginning
                total = have + int(answer.headers["Content-Length"])
                if shutil.disk_usage(folder).free < total - have + 200_000_000:
                    raise Problem("Not enough free disk space", f"The speech model needs {total // 1_000_000} MB. Free some space.")
                with open(part, "ab" if have else "wb") as file:
                    while go_on() and (block := answer.read(1 << 18)):
                        file.write(block)
                        have += len(block)
                        progress(have / total)
            if have >= total:
                break
        except urllib.error.HTTPError as error:
            if error.code != 416:  # 416: everything is here already
                raise Problem(NO_DOWNLOAD, f"The website answered with error {error.code}. The app tries again soon.") from None
            break
        except OSError as error:
            log.info("download: %s", error)
        tries = 0 if have > started else tries + 1  # goes on for as long as it helps
        time.sleep(min(2**tries, 15))
    else:
        raise Problem(NO_DOWNLOAD, "Check the internet connection. The app tries again soon.")
    if not _is_model(part, sha256):
        part.unlink()
        raise Problem("The speech model arrived damaged", "The app downloads it again.")
    part.replace(folder / MODEL)
    return folder / MODEL


# ---------- Whisper ----------
def end_with_app(process):
    """Windows ends this process when the app ends, even if the app crashes or is stopped in the Task Manager."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [
            ("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("sizes", ctypes.c_size_t * 2),
            ("processes", wintypes.DWORD), ("affinity", ctypes.c_size_t), ("classes", wintypes.DWORD * 2),
            ("io", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4),
        ]  # fmt: skip

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)  # Windows closes it when the app ends
    limits = Limits(flags=0x2000)  # end everything in it when it is closed
    if not (
        kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        and kernel.AssignProcessToJobObject(job, int(process._handle))
    ):
        log.warning("the speech program may outlive the app: error %s", ctypes.get_last_error())


class WhisperServer:
    """whisper.cpp's own server. The model stays loaded, so every text comes quickly."""

    def __init__(self, program, model, *options):
        self.program, self.model, self.options = program, model, options
        self.process = None
        self.over = False
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))  # only this computer can reach it
            self.port = free.getsockname()[1]

    def start(self):
        # Its notes hold what you say, so they are thrown away, except when the build checks the app.
        notes = open(os.environ.get("PTT_WHISPER_LOG", os.devnull), "ab")
        self.process = subprocess.Popen(
            [self.program, "-m", self.model, "--host", "127.0.0.1", "--port", str(self.port), "-nt",
             "-t", str(max(2, min(8, (os.cpu_count() or 4) // 2 + 1))), *self.options],
            stdin=subprocess.DEVNULL, stdout=notes, stderr=notes, **HIDDEN,
        )  # fmt: skip
        notes.close()
        end_with_app(self.process)
        if self.over:  # the app was closed just now
            self.stop()
        end = time.monotonic() + 120
        while time.monotonic() < end:
            if self.process.poll() is not None:
                raise Problem(NO_WHISPER, f"{self.program.name} stopped with code {self.process.returncode}.")
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
                return
            except OSError:
                time.sleep(0.1)
        raise Problem(NO_WHISPER, "It took too long to load.")

    def text(self, sound, language):
        if self.process.poll() is not None and not self.over:
            self.start()
        edge = "push-to-talk"
        seconds = min(30, max(LEAST_SECONDS, len(sound) / 2 / RATE + SPARE_SECONDS))
        fields = {"response_format": "json", "language": language, "temperature": "0.0", "audio_ctx": round(seconds * 50)}
        body = b"".join(
            f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode() for name, value in fields.items()
        )
        body += f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n\r\n'.encode()
        body += wav(sound) + f"\r\n--{edge}--\r\n".encode()
        server = http.client.HTTPConnection("127.0.0.1", self.port, timeout=180)
        try:
            server.request("POST", "/inference", body, {"Content-Type": f"multipart/form-data; boundary={edge}"})
            answer = json.loads(server.getresponse().read())
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise Problem(NO_WHISPER, f"{type(error).__name__}. Please say it again.") from None
        finally:
            server.close()
        if "text" not in answer:
            raise Problem(NO_WHISPER, str(answer.get("error", "It gave no text.")))
        return answer["text"]

    def stop(self):
        self.over = True
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()


class WhisperFfmpeg:
    """An ffmpeg with Whisper inside, for running from source. It loads the model again for every text."""

    def __init__(self, program, model):
        self.program, self.model = program, model
        self.process = self.language = None

    def start(self, language="auto"):
        if self.process and self.process.poll() is None and self.language == language:
            return
        self.stop()
        self.language = language
        self.process = subprocess.Popen(
            [self.program, "-hide_banner", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0",
             "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0",
             "-af", f"whisper=model={self.model.name}:language={language}:queue=40:destination=-:format=text",
             "-f", "null", os.devnull],
            cwd=self.model.parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **HIDDEN,
        )  # fmt: skip
        self.process.stdin.write(bytes(RATE // 5 * 2))  # 0.2 s of silence makes it start loading
        self.process.stdin.flush()

    def text(self, sound, language):
        self.start(language)
        process, self.process = self.process, None
        try:
            out, errors = process.communicate(sound + bytes(RATE // 2), timeout=180)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise Problem(NO_WHISPER, "It took too long.") from None
        if process.returncode:
            raise Problem(NO_WHISPER, errors.decode("utf-8", "replace").strip()[-200:])
        self.start(language)  # ready for the next one
        return out.decode("utf-8", "replace")

    def stop(self):
        if self.process:
            self.process.kill()
            self.process.communicate()
            self.process = None


def engines(model):
    """Every Whisper this computer may be able to run, the fastest first."""
    server = HERE / "engine" / ("whisper-server.exe" if sys.platform == "win32" else "whisper-server")
    if server.exists():
        yield WhisperServer(server, model)  # with the graphics card
    if ffmpeg := shutil.which("ffmpeg"):
        yield WhisperFfmpeg(ffmpeg, model)
    if server.exists():
        yield WhisperServer(server, model, "--no-gpu")


def start_whisper(model, language, use=lambda engine: True):
    """Starts Whisper and lets it work once, so your first text is as quick as the next ones.

    use(engine) gets each one before it starts. If it says no, nothing starts any more.
    """
    problem = Problem(NO_WHISPER, "A part of the app is missing. Install it again.")
    for engine in engines(model):
        if not use(engine):
            break
        try:
            engine.start()
            engine.text(bytes(RATE * 2), language)
            return engine
        except (Problem, OSError) as error:
            log.warning("%s: %s %s", type(engine).__name__, error, getattr(error, "fix", ""))
            engine.stop()
            problem = error if isinstance(error, Problem) else Problem(NO_WHISPER, str(error))
    raise problem
