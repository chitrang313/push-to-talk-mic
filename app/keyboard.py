"""Types text where the cursor is, in any app and any language.

A new line is Shift+Enter: a chat then goes on in the same message, and does not send it.
"""

import ctypes
import sys
import time
from array import array

from problem import Problem

SAVED = "The text is saved below, so you can copy it."


def _units(text):
    return array("H", text.encode("utf-16-le"))


def type_text(text):
    for i, line in enumerate(text.split("\n")):
        if i:
            press_enter(shift=True)
        _type_line(line)


if sys.platform == "win32":
    from ctypes import wintypes

    class _Key(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t),
        ]  # fmt: skip

    class _Input(ctypes.Structure):
        class _Union(ctypes.Union):
            _fields_ = [("ki", _Key), ("size", ctypes.c_byte * 32)]

        _anonymous_ = ("u",)
        _fields_ = [("type", wintypes.DWORD), ("u", _Union)]

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.SendInput.argtypes = [wintypes.UINT, wintypes.LPVOID, ctypes.c_int]
    _KEY_UP, _UNICODE, _ENTER, _SHIFT = 0x0002, 0x0004, 0x0D, 0x10

    def _send(keys):
        inputs = (_Input * len(keys))()
        for item, (key, letter, flags) in zip(inputs, keys):
            item.type = 1
            item.ki = _Key(key, letter, flags, 0, 0)
        if _user32.SendInput(len(inputs), inputs, ctypes.sizeof(_Input)) != len(inputs):
            raise Problem("That window did not take the text", "It may be running as administrator. " + SAVED)

    def _type_line(text):
        units = _units(text)
        for i in range(0, len(units), 40):  # small groups, so no app loses letters
            _send([(0, u, _UNICODE | up) for u in units[i : i + 40] for up in (0, _KEY_UP)])
            time.sleep(0.01)

    def press_enter(shift=False):
        enter = [(_ENTER, 0, 0), (_ENTER, 0, _KEY_UP)]
        _send([(_SHIFT, 0, 0), *enter, (_SHIFT, 0, _KEY_UP)] if shift else enter)

    def ask_permission():
        return True

elif sys.platform == "darwin":
    _app = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    _core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    _app.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
    _app.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
    _app.CGEventKeyboardSetUnicodeString.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
    _app.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
    _app.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    _app.AXIsProcessTrusted.restype = ctypes.c_bool
    _app.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
    _app.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
    _core.CFRelease.argtypes = [ctypes.c_void_p]
    _core.CFDictionaryCreate.restype = ctypes.c_void_p
    _core.CFDictionaryCreate.argtypes = [ctypes.c_void_p] * 3 + [ctypes.c_long] + [ctypes.c_void_p] * 2
    _RETURN, _SHIFT = 36, 0x20000

    def _press(key, units=None, held=0):
        if not _app.AXIsProcessTrusted():
            raise Problem(
                "Allow the app to type",
                "Open System Settings, Privacy & Security, Accessibility, and switch on Push-to-talk mic. " + SAVED,
            )
        for down in (True, False):
            event = _app.CGEventCreateKeyboardEvent(None, key, down)
            _app.CGEventSetFlags(event, held)  # held Shift or Cmd must not change the text
            if units is not None:
                _app.CGEventKeyboardSetUnicodeString(event, len(units), units.buffer_info()[0])
            _app.CGEventPost(0, event)
            _core.CFRelease(event)

    def _type_line(text):
        units = _units(text)
        start = 0
        while start < len(units):
            end = min(start + 20, len(units))  # a Mac takes 20 at a time
            if end < len(units) and 0xD800 <= units[end - 1] < 0xDC00:
                end -= 1  # do not cut an emoji in half
            _press(0, units[start:end])
            start = end
            time.sleep(0.005)

    def press_enter(shift=False):
        _press(_RETURN, held=_SHIFT if shift else 0)

    def ask_permission():
        """Shows the Mac's own question the first time. True if typing is allowed."""
        key = (ctypes.c_void_p * 1)(ctypes.c_void_p.in_dll(_app, "kAXTrustedCheckOptionPrompt").value)
        value = (ctypes.c_void_p * 1)(ctypes.c_void_p.in_dll(_core, "kCFBooleanTrue").value)
        rules = [
            ctypes.addressof(ctypes.c_byte.in_dll(_core, f"kCFTypeDictionary{kind}CallBacks")) for kind in ("Key", "Value")
        ]
        options = _core.CFDictionaryCreate(None, key, value, 1, *rules)
        try:
            return _app.AXIsProcessTrustedWithOptions(options)
        finally:
            _core.CFRelease(options)
