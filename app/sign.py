"""A small sign over all other windows, so you see that the mic hears you. Windows only.

It never takes the cursor away from the window you write in, and clicks go through it.
"""

import ctypes
import tkinter as tk

import style
from pictures import disc
from style import LIGHTS

_CLICK_THROUGH, _NOT_IN_TASKBAR, _LAYERED, _NEVER_IN_FRONT = 0x20, 0x80, 0x80000, 0x8000000
_STYLE, _WORK_AREA, _SHOW_BEHIND = -20, 0x30, 4


class Sign(tk.Toplevel):
    def __init__(self, window):
        super().__init__(window.root)
        self.window, self.shown, self.seen, self.pictures = window, None, 0.0, {}
        px = window.px
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True, "-alpha", 0.0)
        self.protocol("WM_DELETE_WINDOW", window.close)  # you cannot click it: this is Windows that wants the whole app to end
        self.box = tk.Frame(self, padx=px(14), pady=px(9))
        self.box.pack()
        self.light = tk.Label(self.box, bd=0, padx=0, pady=0)
        self.light.pack(side="left")
        self.title_ = tk.Label(self.box, font=window.font(13), bd=0)
        self.title_.pack(side="left", padx=(px(8), 0))
        self.hint = tk.Label(self.box, font=window.font(12), bd=0)
        self.hint.pack(side="left", padx=(px(4), 0))
        self.update_idletasks()
        user, handle = ctypes.windll.user32, int(self.frame(), 16)
        style = user.GetWindowLongW(handle, _STYLE)
        user.SetWindowLongW(handle, _STYLE, style | _CLICK_THROUGH | _NOT_IN_TASKBAR | _LAYERED | _NEVER_IN_FRONT)
        user.ShowWindow(handle, _SHOW_BEHIND)  # from now on it is always there, only not seen. Tk itself would take the cursor
        self.tk.call("wm", "state", self, "normal")

    def show(self, light, title, hint):
        now = (light, title, hint)
        if now != self.shown:
            self.shown = now
            colours = style.signal(light)
            for part in (self.box, self.light, self.title_, self.hint):
                part.config(bg=colours.back)
            self.light.config(image=self._lamp(light, colours.back))
            self.title_.config(text=title, fg=colours.text)
            self.hint.config(text=hint, fg=colours.quiet)
            self.update_idletasks()
            area = (ctypes.c_long * 4)()
            ctypes.windll.user32.SystemParametersInfoW(_WORK_AREA, 0, area, 0)
            wide, high = self.winfo_reqwidth(), self.winfo_reqheight()
            self.geometry(f"{wide}x{high}+{(area[0] + area[2] - wide) // 2}+{area[3] - high - self.window.px(24)}")
        self._see(0.96)

    def _lamp(self, light, back):
        if (light, back) not in self.pictures:
            size = self.window.px(16)
            layers = [(size / 2 - 1, 1.2, "#FFFFFF", 1)] + ([(size / 4, 1.2, LIGHTS[light], 1)] if light != "red" else [])
            self.pictures[light, back] = disc(size, layers, back)
        return self.pictures[light, back]

    def hide(self):
        self.shown = None
        self._see(0.0)

    def _see(self, much):
        if much != self.seen:
            self.seen = much
            self.attributes("-alpha", much)
