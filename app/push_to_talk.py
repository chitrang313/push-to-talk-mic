"""Push-to-talk typing for the ESP32-S3 mic.

Hold the button and talk: the words are typed where your cursor is.
Press the button twice quickly: Enter is pressed.

Everything runs on this PC. Your voice stays in memory and is never saved to a file.
Needs only Python and ffmpeg (with Whisper built in). Windows only for now.
"""

import array
import ctypes
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import winreg
import zlib
from ctypes import wintypes

LANGUAGE = "auto"  # "auto", "en", "hi" or "gu". Or start it with: push_to_talk.py en
MODEL = "models/ggml-large-v3-turbo-q5_0.bin"

HERE = os.path.dirname(os.path.abspath(__file__))
RATE = 16000  # sound samples per second, set by the firmware
QUIET_DB = -46  # anything quieter than this has no speech in it


# ---------- What the board sends ----------
class Link:
    """Takes the bytes from the board apart into text lines and recordings."""

    def __init__(self):
        self.data = bytearray()
        self.want = 0  # bytes of sound still to come in this piece
        self.sound = None  # the recording that is arriving, while the button is held

    def feed(self, new):
        self.data += new
        items = []
        while True:
            if self.want:
                piece = self.data[: self.want]
                del self.data[: len(piece)]
                self.want -= len(piece)
                if self.sound is not None:
                    self.sound += piece
                if self.want:
                    return items
                continue
            end = self.data.find(b"\n")
            if end < 0:
                del self.data[:-500]  # noise without line ends must not pile up
                return items
            line = self.data[:end].decode("ascii", "replace").strip()
            del self.data[: end + 1]
            signal = re.search(r"@(START|S|END)( \d+)?( [0-9A-F]{8})?$", line)
            kind = signal and signal[1]
            if self.sound is not None and (kind == "START" or line.startswith("SOUND")):
                items.append(("damaged", None))  # its end never arrived
                self.sound = None
            if kind == "START":
                self.sound = bytearray()
                items.append(("start", None))
            elif kind == "S" and signal[2]:
                self.want = min(int(signal[2]), 1024)
            elif kind == "END" and signal[3] and self.sound is not None:
                complete = len(self.sound) == int(signal[2]) and zlib.crc32(self.sound) == int(signal[3], 16)
                items.append(("sound", bytes(self.sound)) if complete else ("damaged", None))
                self.sound = None
            elif line and not kind:
                items.append(("line", line))


# ---------- USB cable ----------
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
for _name in ("GetCommState", "SetCommState", "SetCommTimeouts"):
    getattr(kernel32, _name).argtypes = [wintypes.HANDLE, wintypes.LPVOID]
kernel32.SetupComm.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
for _name in ("ReadFile", "WriteFile"):
    getattr(kernel32, _name).argtypes = [
        wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
    ]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


class DCB(ctypes.Structure):
    _fields_ = [
        ("DCBlength", wintypes.DWORD), ("BaudRate", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("wReserved", wintypes.WORD), ("XonLim", wintypes.WORD), ("XoffLim", wintypes.WORD),
        ("ByteSize", ctypes.c_ubyte), ("Parity", ctypes.c_ubyte), ("StopBits", ctypes.c_ubyte),
        ("chars", ctypes.c_char * 5), ("wReserved1", wintypes.WORD),
    ]


class UsbPort:
    def __init__(self, name):
        read_write, open_existing = 0xC0000000, 3
        self.handle = kernel32.CreateFileW(rf"\\.\{name}", read_write, 0, None, open_existing, 0, None)
        if self.handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        dcb = DCB(DCBlength=ctypes.sizeof(DCB))
        self._check(kernel32.GetCommState(self.handle, ctypes.byref(dcb)))
        dcb.BaudRate, dcb.ByteSize, dcb.Parity, dcb.StopBits = 921600, 8, 0, 0
        dcb.flags = 1  # binary; DTR and RTS stay off, because they can restart the board
        self._check(kernel32.SetCommState(self.handle, ctypes.byref(dcb)))
        kernel32.SetupComm(self.handle, 262144, 4096)
        # Read returns as soon as something arrives, or empty after 100 ms.
        timeouts = (wintypes.DWORD * 5)(0xFFFFFFFF, 0xFFFFFFFF, 100, 0, 1000)
        self._check(kernel32.SetCommTimeouts(self.handle, ctypes.byref(timeouts)))
        self.buffer = ctypes.create_string_buffer(65536)

    def _check(self, ok):
        if not ok:
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def read(self):
        count = wintypes.DWORD()
        self._check(kernel32.ReadFile(self.handle, self.buffer, len(self.buffer), ctypes.byref(count), None))
        return self.buffer.raw[: count.value]

    def write(self, data):
        count = wintypes.DWORD()
        self._check(kernel32.WriteFile(self.handle, data, len(data), ctypes.byref(count), None))

    def close(self):
        if self.handle is not None:
            kernel32.CloseHandle(self.handle)
            self.handle = None


def _subkeys(key):
    for i in range(winreg.QueryInfoKey(key)[0]):
        yield winreg.EnumKey(key, i)


def find_board():
    """The COM port of a plugged-in ESP32-S3, or None."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
            present = {winreg.EnumValue(key, i)[1] for i in range(winreg.QueryInfoKey(key)[1])}
    except OSError:
        return None
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\USB") as usb:
        ids = [k for k in _subkeys(usb) if k.upper().startswith(("VID_303A&", "VID_1A86&PID_55D"))]
        for device in sorted(ids, reverse=True):  # the socket beside 5Vin first
            with winreg.OpenKey(usb, device) as key:
                for instance in _subkeys(key):
                    try:
                        with winreg.OpenKey(key, instance + r"\Device Parameters") as params:
                            port = winreg.QueryValueEx(params, "PortName")[0]
                    except OSError:
                        continue
                    if port in present:
                        return port
    return None


# ---------- Speech to text ----------
class Whisper:
    """ffmpeg with Whisper inside. It loads the model while you are still talking."""

    def __init__(self):
        self.process = None

    def prepare(self):
        if self.process and self.process.poll() is None:
            return
        self.process = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-probesize", "32", "-analyzeduration", "0",
             "-f", "s16le", "-ar", str(RATE), "-ac", "1", "-i", "pipe:0",
             "-af", f"whisper=model={MODEL}:language={LANGUAGE}:queue=40:destination=-:format=text",
             "-f", "null", os.devnull],
            cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.process.stdin.write(bytes(RATE // 5 * 2))  # 0.2 s of silence makes it start loading
        self.process.stdin.flush()

    def text(self, sound):
        self.prepare()
        process, self.process = self.process, None
        try:
            out, errors = process.communicate(sound + bytes(RATE // 2), timeout=90)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise RuntimeError("Whisper took longer than 90 seconds.") from None
        if process.returncode:
            raise RuntimeError("Whisper failed: " + errors.decode("utf-8", "replace").strip()[-300:])
        return speech_only(" ".join(out.decode("utf-8", "replace").split()))

    def close(self):
        if self.process:
            self.process.kill()


def speech_only(text):
    """Nothing, if Whisper only heard noise. Then it writes "." or notes like *wind* or [Music]."""
    without_notes = re.sub(r"\*[^*]*\*|\[[^\]]*\]|\([^)]*\)", "", text)
    return text if any(c.isalnum() for c in without_notes) else ""


def loudest_db(sound):
    """Loudness of the loudest 50 ms. 0 is the maximum."""
    samples = array.array("h", sound)
    best = 1
    for i in range(0, len(samples), 800):
        part = samples[i : i + 800]
        best = max(best, sum(s * s for s in part) / len(part))
    return 10 * math.log10(best / 32768**2)


# ---------- Typing ----------
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t),
    ]


class INPUT(ctypes.Structure):
    class _Union(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("size", ctypes.c_byte * 32)]

    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SendInput.argtypes = [wintypes.UINT, wintypes.LPVOID, ctypes.c_int]
KEY_UP, UNICODE, ENTER = 0x0002, 0x0004, 0x0D


def _send(keys):
    inputs = (INPUT * len(keys))()
    for item, (vk, scan, flags) in zip(inputs, keys):
        item.type = 1
        item.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    if user32.SendInput(len(inputs), inputs, ctypes.sizeof(INPUT)) != len(inputs):
        print("Windows did not let me type there. Is that window running as administrator?")


def type_text(text):
    units = array.array("H", text.encode("utf-16-le"))
    for i in range(0, len(units), 40):  # small groups, so no app loses letters
        _send([(0, u, UNICODE | up) for u in units[i : i + 40] for up in (0, KEY_UP)])
        time.sleep(0.01)


def press_enter():
    _send([(ENTER, 0, 0), (ENTER, 0, KEY_UP)])


# ---------- Main parts ----------
def work(jobs, whisper):
    """Handles recordings and Enter in the order they happened."""
    while True:
        kind, sound = jobs.get()
        try:
            if kind == "prepare":
                whisper.prepare()
            elif kind == "enter":
                press_enter()
                print("[Enter]")
            elif len(sound) < RATE * 2 * 0.3 or loudest_db(sound) < QUIET_DB:
                print("(no speech heard)")
            else:
                start = time.perf_counter()
                text = whisper.text(sound)
                took = time.perf_counter() - start
                if text:
                    type_text(text + " ")
                print(f"{text or '(no words found)'}   [{len(sound) / 2 / RATE:.1f} s of speech, {took:.1f} s to write]")
                whisper.prepare()  # ready for the next one
        except Exception as error:  # one bad recording must not stop the app
            print(f"Problem: {error}")


def listen(port, jobs):
    link = Link()
    last_hello = last_data = 0.0
    while True:
        now = time.monotonic()
        if now - last_hello >= 2:
            port.write(b"live\n")  # tells the board to send the sound while you talk
            last_hello = now
        data = port.read()
        if not data:
            if link.sound is not None and now - last_data > 3:
                link = Link()
                print("The recording stopped half way. Please say it again.")
            continue
        last_data = now
        for kind, value in link.feed(data):
            if kind == "start":
                jobs.put(("prepare", None))
            elif kind == "sound":
                jobs.put(("sound", value))
            elif kind == "damaged":
                print("The recording arrived damaged. Please say it again.")
            elif value.endswith("double press = ENTER"):
                jobs.put(("enter", None))
            elif value.startswith("MIC") and "OK" not in value or "STOP" in value or "longest recording" in value:
                print(value)


def main():
    global LANGUAGE
    if len(sys.argv) > 1:
        LANGUAGE = sys.argv[1]
    if LANGUAGE not in ("auto", "en", "hi", "gu"):
        sys.exit("The language must be auto, en, hi or gu.")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg was not found.")
    if not os.path.exists(os.path.join(HERE, MODEL)):
        sys.exit(f"The Whisper model is missing: {os.path.join(HERE, MODEL)}")

    whisper = Whisper()
    jobs = queue.Queue()
    threading.Thread(target=work, args=(jobs, whisper), daemon=True).start()
    print("Push-to-talk is on. Click where you want the text, hold the button and talk.")
    print("Press twice quickly for Enter. Press Ctrl+C here to stop.")
    jobs.put(("prepare", None))  # the first load is slow, so do it before you talk
    told = None
    try:
        while True:
            name = find_board()
            if not name:
                if told != "missing":
                    print("Waiting for the board. Plug in its USB cable, with the slide switch off.")
                    told = "missing"
                time.sleep(1)
                continue
            port = None
            try:
                port = UsbPort(name)
                print(f"Connected on {name}.")
                told = None
                listen(port, jobs)
            except PermissionError:
                if told != "busy":
                    print(f"{name} is used by another program. Close the mic test or the Serial Monitor.")
                    told = "busy"
                time.sleep(2)
            except OSError:
                if port:
                    print("The board was unplugged.")
                time.sleep(1)
            finally:
                if port:
                    port.close()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        whisper.close()


if __name__ == "__main__":
    main()
