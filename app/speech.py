"""Turns sound into text with Whisper, on this computer only."""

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
from array import array
from pathlib import Path

from link import RATE
from problem import Problem

log = logging.getLogger(__name__)

NO_WHISPER = "The speech program did not work"

SHORTEST = 0.3  # seconds
QUIET_DB = -46  # anything quieter than this has no speech in it
STEADY_DB = 8  # speech goes up and down by 15 dB and more, a fan or an empty room by less than 5
# Whisper normally works through 30 seconds, however short you talk. Less gives the same words sooner. But with only
# 5 seconds more than your speech it makes more mistakes in Hindi, and with less than 10 in all it writes "Yes. Yes."
SPARE_SECONDS, LEAST_SECONDS = 9, 15
SURE = 0.9  # English is never less than that, unless it is one short word or full of noise
A_BIT = 0.03  # of the chance for English. Real English has no Hindi in it at all
WORDS_SECONDS = 2.2  # with your words, shorter speech in noise got half as many mistakes again. Longer speech got fewer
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


def heard_language(chances, last):
    """English or Hindi, from Whisper's chance for each of its 99 languages.

    Whisper takes the likeliest of all 99. That goes wrong when you say little: Hindi then becomes Chinese, or it is
    translated to English. If it is not clear, you most likely go on in the same language as the last time.
    """
    english, hindi = chances.get("en", 0), chances.get("hi", 0)
    if hindi > english * A_BIT:
        return "hi"
    return "en" if english >= SURE else last


def wav(sound):
    head = struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 36 + len(sound), b"WAVEfmt ", 16, 1, 1, RATE, RATE * 2, 2, 16, b"data", len(sound))
    return head + sound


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
        self.last = "en"  # the language you spoke the last time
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

    def text(self, sound, language, words="", to_english=False):
        """What you said. language: "en", "hi" or "auto". words: names it should know."""
        if language != "auto":
            return self._ask(sound, language, words, to_english)["text"]
        # It writes with the language of the last time and tells the chances. Only after a change it has to write again.
        answer = self._ask(sound, self.last, words, to_english, response_format="verbose_json")
        before, self.last = self.last, heard_language(answer.get("language_probabilities", {}), self.last)
        return answer["text"] if self.last == before else self._ask(sound, self.last, words, to_english)["text"]

    def _ask(self, sound, language, words, to_english, **options):
        if self.process.poll() is not None and not self.over:
            self.start()
        edge = "push-to-talk"
        seconds = min(30, max(LEAST_SECONDS, len(sound) / 2 / RATE + SPARE_SECONDS))
        fields = {"response_format": "json", "language": language, "temperature": "0.0", "audio_ctx": round(seconds * 50), **options}
        if language != "en":
            fields["translate"] = "true" if to_english else "false"
        elif words and len(sound) / 2 / RATE >= WORDS_SECONDS:  # never with Hindi: they turn it into English letters
            fields["prompt"] = words.rstrip(" ,.") + "."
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
        return answer

    def stop(self):
        self.over = True
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()


class WhisperFfmpeg:
    """An ffmpeg with Whisper inside, for running from source. It loads the model again for every text.

    It does not know your words, cannot translate, and guesses between all languages.
    """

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

    def text(self, sound, language, words="", to_english=False):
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
