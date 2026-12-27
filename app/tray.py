"""The icon near the clock of Windows. It also brings the app to the front if you open it a second time."""

import ctypes
import logging
import sys
import threading
from ctypes import wintypes
from pathlib import Path

import settings

log = logging.getLogger(__name__)

_NAME = "PushToTalkMicTray"  # of the hidden window that gets the clicks
_CLOSE, _LEFT, _RIGHT, _NULL = 0x10, 0x202, 0x205, 0
_CLICK, _OPEN, _ICON = 0x8001, 0x8002, 0x8003  # our own messages
_ADD, _REMOVE = 0, 2

_user = ctypes.WinDLL("user32", use_last_error=True)
_shell = ctypes.WinDLL("shell32", use_last_error=True)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_Answer = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _Class(ctypes.Structure):  # WNDCLASSW
    _fields_ = [
        ("style", wintypes.UINT), ("answer", _Answer), ("extra", ctypes.c_int), ("more", ctypes.c_int),
        ("program", wintypes.HINSTANCE), ("icon", wintypes.HICON), ("cursor", wintypes.HANDLE), ("brush", wintypes.HANDLE),
        ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR),
    ]  # fmt: skip


class _Icon(ctypes.Structure):  # NOTIFYICONDATAW
    _fields_ = [
        ("size", wintypes.DWORD), ("window", wintypes.HWND), ("id", wintypes.UINT), ("flags", wintypes.UINT),
        ("message", wintypes.UINT), ("icon", wintypes.HICON), ("tip", wintypes.WCHAR * 128), ("state", wintypes.DWORD),
        ("mask", wintypes.DWORD), ("info", wintypes.WCHAR * 256), ("version", wintypes.UINT), ("title", wintypes.WCHAR * 64),
        ("kind", wintypes.DWORD), ("guid", ctypes.c_byte * 16), ("balloon", wintypes.HICON),
    ]  # fmt: skip


for _function, _result, *_arguments in (
    (_user.DefWindowProcW, ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM),
    (_user.RegisterClassW, wintypes.ATOM, ctypes.POINTER(_Class)),
    (_user.CreateWindowExW, wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4,
     wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID),
    (_user.FindWindowW, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR),
    (_user.PostMessageW, wintypes.BOOL, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM),
    (_user.GetMessageW, ctypes.c_int, ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT),
    (_user.DispatchMessageW, ctypes.c_ssize_t, ctypes.POINTER(wintypes.MSG)),
    (_user.SetForegroundWindow, wintypes.BOOL, wintypes.HWND),
    (_user.DestroyWindow, wintypes.BOOL, wintypes.HWND),
    (_user.LoadImageW, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT),
    (_user.CreatePopupMenu, wintypes.HMENU),
    (_user.AppendMenuW, wintypes.BOOL, wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR),
    (_user.TrackPopupMenu, ctypes.c_int, wintypes.HMENU, wintypes.UINT, *[ctypes.c_int] * 3, wintypes.HWND, wintypes.LPVOID),
    (_user.DestroyMenu, wintypes.BOOL, wintypes.HMENU),
    (_shell.ExtractIconW, wintypes.HICON, wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT),
    (_shell.Shell_NotifyIconW, wintypes.BOOL, wintypes.DWORD, ctypes.POINTER(_Icon)),
    (_kernel.GetModuleHandleW, wintypes.HMODULE, wintypes.LPCWSTR),
):  # fmt: skip
    _function.restype, _function.argtypes = _result, _arguments


def open_running():
    """Asks the app that is open already to show its window. False if there is none that can."""
    window = _user.FindWindowW(_NAME, None)
    if not window:
        return False
    _user.AllowSetForegroundWindow(-1)
    return bool(_user.PostMessageW(window, _OPEN, 0, 0))


class Tray:
    """Works in its own thread. It calls tell("open") or tell("quit")."""

    def __init__(self, tell):
        self.tell, self.window, self.visible = tell, None, False
        self.there = threading.Event()
        threading.Thread(target=self._run, name="tray", daemon=True).start()
        self.there.wait(2)

    def show(self, yes):
        if self.window:
            _user.PostMessageW(self.window, _ICON, bool(yes), 0)

    def close(self):
        if self.window:
            _user.SendMessageTimeoutW(wintypes.HWND(self.window), _CLOSE, 0, 0, 2, 1000, None)  # so no dead icon stays

    def _run(self):
        try:
            program = _kernel.GetModuleHandleW(None)
            self.answer = _Answer(self._answer)  # kept, or Python throws it away while Windows still uses it
            _user.RegisterClassW(_Class(answer=self.answer, program=program, name=_NAME))
            self.again = _user.RegisterWindowMessageW("TaskbarCreated")  # Windows Explorer has started again
            self.window = _user.CreateWindowExW(0, _NAME, settings.NAME, 0, 0, 0, 0, 0, None, None, program, None)
            self.icon = self._picture(program)
        finally:
            self.there.set()
        message = wintypes.MSG()
        while self.window and _user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            _user.DispatchMessageW(ctypes.byref(message))

    @staticmethod
    def _picture(program):
        if getattr(sys, "frozen", False):
            return _shell.ExtractIconW(program, sys.executable, 0)
        return _user.LoadImageW(None, str(Path(__file__).parents[1] / "build" / "icon.ico"), 1, 0, 0, 0x50)

    def _notify(self, what):
        icon = _Icon(window=self.window, id=1, flags=7, message=_CLICK, icon=self.icon, tip=settings.NAME)
        icon.size = ctypes.sizeof(icon)
        if not _shell.Shell_NotifyIconW(what, ctypes.byref(icon)):
            log.warning("the icon near the clock: %s did not work", "add" if what == _ADD else "remove")

    def _answer(self, window, message, first, second):
        if message == _CLICK and second == _LEFT or message == _OPEN:
            self.tell("open")
        elif message == _CLICK and second == _RIGHT:
            self._menu()
        elif message == _ICON and bool(first) != self.visible:
            self.visible = bool(first)
            self._notify(_ADD if self.visible else _REMOVE)
        elif message == self.again and self.visible:
            self._notify(_ADD)
        elif message == _CLOSE:
            if self.visible:
                self._notify(_REMOVE)
            _user.DestroyWindow(window)
            self.window = None
            _user.PostQuitMessage(0)
        else:
            return _user.DefWindowProcW(window, message, first, second)
        return 0

    def _menu(self):
        menu, place = _user.CreatePopupMenu(), wintypes.POINT()
        _user.AppendMenuW(menu, 0, 1, "Open")
        _user.AppendMenuW(menu, 0, 2, "Quit")
        _user.GetCursorPos(ctypes.byref(place))
        _user.SetForegroundWindow(self.window)  # or the menu does not close when you click somewhere else
        chosen = _user.TrackPopupMenu(menu, 0x100 | 0x20, place.x, place.y, 0, self.window, None)
        _user.PostMessageW(self.window, _NULL, 0, 0)
        _user.DestroyMenu(menu)
        if chosen:
            self.tell("open" if chosen == 1 else "quit")
