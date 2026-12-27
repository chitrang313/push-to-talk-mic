"""The app window. It looks like the board: green mask, gold pads, a white label, and the mic's own light."""

import math
import queue
import sys
import tkinter as tk
from collections import deque

import settings as files
from chooser import Chooser
from model import MODELS
from state import State
from style import DIM, FAINT_INK, FONT, GOLD, HAND, INK, LIGHTS, MASK, SILK, TEXT_FONT, TRACE

STEPS = ("listening", "converting", "typed")
LANGUAGES = {"auto": "Automatic", "en": "English", "hi": "Hindi"}
WAYS = {"auto": "Automatic", "bluetooth": "Bluetooth", "usb": "USB cable"}

WIDTH, HEAD, FRAME_MS, KEEP = 430, 236, 33, 50


def _rgb(colour):
    return [int(colour[i : i + 2], 16) for i in (1, 3, 5)]


def disc(size, layers, background):
    """A smooth round picture. Tk itself draws circles with steps. layers: (radius, soft edge, colour, strength)"""
    middle = (size - 1) / 2
    layers = [(radius, soft, _rgb(colour), strength) for radius, soft, colour, strength in layers]
    pixels = bytearray()
    for y in range(size):
        for x in range(size):
            far = math.hypot(x - middle, y - middle)
            here = _rgb(background)
            for radius, soft, colour, strength in layers:
                cover = max(0.0, min(1.0, (radius - far) / soft + 0.5)) * strength
                if cover:
                    here = [h + (c - h) * cover for h, c in zip(here, colour)]
            pixels += bytes(round(h) for h in here)
    return tk.PhotoImage(data=b"P6 %d %d 255\n" % (size, size) + pixels, format="ppm")


class Setting(tk.Frame):
    """Its name and its value. A click opens something. Works with mouse and keyboard, the same on Windows and Mac."""

    def __init__(self, parent, window, name, open_it):
        super().__init__(parent, bg=MASK)
        tk.Label(self, text=name, bg=MASK, fg=DIM, font=window.font(10)).pack(anchor="w")
        self.label = tk.Label(self, bg=MASK, fg=SILK, font=window.font(12), cursor=HAND, takefocus=1,
                              highlightthickness=1, highlightbackground=MASK, highlightcolor=GOLD)  # fmt: skip
        self.label.pack(anchor="w")
        for event in ("<Button-1>", "<space>", "<Return>", "<Down>"):
            self.label.bind(event, lambda _: open_it())

    def say(self, text):
        self.label.config(text=text + "  \u25be")


class Choice(Setting):
    """A setting with a small menu."""

    def __init__(self, parent, window, name, options, value, chosen, extra=()):
        super().__init__(parent, window, name, self.open)
        self.options, self.chosen = options, chosen
        self.menu = tk.Menu(self, tearoff=False, font=window.font(11))
        for key, text in options.items():
            self.menu.add_command(label=text, command=lambda key=key: self.choose(key))
        for text, action in extra:
            self.menu.add_separator()
            self.menu.add_command(label=text, command=action)
        self.say(options[value])

    def open(self):
        self.menu.tk_popup(self.label.winfo_rootx(), self.label.winfo_rooty() + self.label.winfo_height())

    def choose(self, value):
        self.say(self.options[value])
        self.chosen(value)


class Window:
    is_mac = sys.platform == "darwin"

    def __init__(self, settings, core_factory):
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on every screen
        self.root = root = tk.Tk()
        root.withdraw()
        self.scale = root.winfo_fpixels("1i") / 96 if sys.platform == "win32" else 1
        self.settings = settings
        self.state = State()
        self.news = queue.SimpleQueue()  # the core works in other threads, and Tk allows only one
        self.levels = deque(maxlen=60)
        self.loud = 0.0
        self.busy = 0
        self.drawn = None
        self.chooser = None
        self._pictures()
        self._build()
        self.core = core_factory(lambda event, value: self.news.put((event, value)))
        self.actions = {
            "Restart Bluetooth": self.core.restart_bluetooth,
            "Cancel": self.core.cancel_download,
            "Download": self.core.download,
        }
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("::tk::mac::Quit", self.close)
            root.createcommand("::tk::mac::ReopenApplication", root.deiconify)
        root.bind("<FocusIn>", lambda _: self.in_front(True))
        root.bind("<FocusOut>", lambda _: self.in_front(False))

    def px(self, size):
        return round(size * self.scale)

    def font(self, size, family=FONT, weight="normal"):
        return (family, -self.px(size * 1.25), weight)  # minus: pixels, the same size on every system

    # ---------- Building ----------
    def _pictures(self):
        size, r = self.px(64), self.px(11)
        self.light = {
            name: disc(size, [(r * 2.1, r * 1.9, colour, 0.0 if name == "off" else 0.35), (r, 1.2, colour, 1),
                              (r * 0.55, r * 0.9, "#FFFFFF", 0.0 if name == "off" else 0.55)], MASK)
            for name, colour in LIGHTS.items()
        }  # fmt: skip
        size, r = self.px(24), self.px(10)
        self.pad = {
            on: disc(size, [(r, 1.2, GOLD if on else TRACE, 1), (r * 0.45, 1.2, MASK, 1)], MASK) for on in (True, False)
        }
        size, r = self.px(12), self.px(4)
        self.dot = {on: disc(size, [(r, 1.2, GOLD if on else TRACE, 1)], MASK) for on in (True, False)}
        self.icon = disc(64, [(31, 1.2, MASK, 1), (23, 1.2, GOLD, 1), (12, 1.2, MASK, 1)], "#0E3A35")

    def _build(self):
        root, px = self.root, self.px
        root.title(files.NAME)
        root.configure(bg=MASK)
        root.iconphoto(True, self.icon)
        root.geometry(f"{px(WIDTH)}x{px(640)}")
        root.minsize(px(WIDTH), px(500))

        self.head = tk.Canvas(root, height=px(HEAD), bg=MASK, highlightthickness=0)
        self.head.pack(fill="x")
        self.head.bind("<Configure>", lambda _: self._redraw())
        self.clickable = {}  # what the button and the link in the picture do now
        for tag in ("button", "link"):
            self.head.tag_bind(tag, "<Button-1>", lambda _, tag=tag: self.actions[self.clickable[tag]]())
            self.head.tag_bind(tag, "<Enter>", lambda _: self.head.config(cursor=HAND))
            self.head.tag_bind(tag, "<Leave>", lambda _: self.head.config(cursor=""))

        below = tk.Frame(root, bg=MASK, padx=px(24), pady=px(14))
        below.pack(side="bottom", fill="x")
        below.columnconfigure((0, 1), weight=1, uniform="half")
        Choice(below, self, "Language you speak", LANGUAGES, self._valid("language", LANGUAGES),
               lambda v: self._set("language", v)).grid(row=0, column=0, sticky="w")  # fmt: skip
        Choice(below, self, "Connect by", WAYS, self._valid("connect", WAYS), lambda v: self._set("connect", v),
               [("Use a new mic", lambda: self.core.forget_mic())]).grid(row=0, column=1, sticky="w")  # fmt: skip
        self.model_setting = Setting(below, self, "Speech model", self.choose_model)
        self.model_setting.grid(row=1, column=0, sticky="w", pady=(px(10), 0))
        if files.can_autostart:
            self._autostart_choice(below).grid(row=1, column=1, sticky="sw")

        paper = tk.Frame(root, bg=SILK)
        paper.pack(fill="both", expand=True, padx=px(16))
        top = tk.Frame(paper, bg=SILK, padx=px(16), pady=px(12))
        top.pack(fill="x")
        tk.Label(top, text="What you said", bg=SILK, fg=INK, font=self.font(13, weight="bold"), padx=0, bd=0).pack(side="left")
        self.told = tk.Label(top, text="", bg=SILK, fg=FAINT_INK, font=self.font(10))
        self.told.pack(side="right")
        self.said = tk.Text(paper, bg=SILK, fg=INK, font=self.font(12, TEXT_FONT), wrap="word", relief="flat", bd=0,
                            highlightthickness=0, padx=px(16), pady=0, cursor="arrow", spacing1=px(4), spacing3=px(4),
                            selectbackground="#C9DED3", selectforeground=INK, height=1)  # fmt: skip
        self.said.pack(fill="both", expand=True, pady=(0, px(12)))
        self.said.tag_config("copy", foreground="#0B6B57", font=self.font(10), spacing3=px(12))
        self.said.tag_config("empty", foreground=FAINT_INK)
        self.said.insert("end", "Click where you want the text, hold the button on the mic, and talk.", "empty")
        self.said.bind("<Key>", self._reading_only)
        self.empty = True

    def _autostart_choice(self, parent):
        on = tk.BooleanVar(value=files.autostarts())
        return tk.Checkbutton(parent, text="Open at start-up", variable=on, bg=MASK, fg=SILK, selectcolor=MASK,
                              activebackground=MASK, activeforeground=SILK, font=self.font(12), bd=0, cursor=HAND,
                              highlightthickness=1, highlightbackground=MASK, highlightcolor=GOLD, padx=0,
                              command=lambda: files.set_autostart(on.get()))  # fmt: skip

    def _valid(self, name, options):
        if self.settings[name] not in options:
            self.settings[name] = "auto"
        return self.settings[name]

    def _set(self, name, value):
        self.settings[name] = value
        if name == "connect":
            self.core.reconnect()

    def choose_model(self):
        if self.chooser and self.chooser.winfo_exists():
            self.chooser.lift()
        else:
            self.chooser = Chooser(self)

    def _show_model(self):
        """The name in the settings, with how much has arrived while it is being downloaded."""
        chosen = self.settings["model"]
        coming = self.state.download is not None and not self.state.cancelled and self.state.wanted == chosen
        self.model_setting.say(MODELS[chosen].name + (f", {self.state.download:.0%}" if coming else ""))
        if self.chooser and self.chooser.winfo_exists():
            self.chooser.refresh()

    # ---------- What happens ----------
    def in_front(self, yes):
        self.core.in_front = yes

    def _tick(self):
        while not self.news.empty():
            event, value = self.news.get()
            if event == "level":
                self.loud = max(self.loud, value)
                continue
            if (event, value) == ("activity", "listening"):
                self.levels.clear()
            self.state.on(event, value)
            if event == "text":
                self._add(value[0])
        self._redraw()
        self.root.after(FRAME_MS, self._tick)

    def _add(self, text):
        """Shows the newest text first."""
        if self.empty:
            self.said.delete("1.0", "end")
            self.empty = False
        link = f"copy{self.busy}"
        self.busy += 1
        self.said.insert("1.0", text + "\n", (), "Copy", ("copy", link), "\n", ("copy",))
        self.said.tag_bind(link, "<Button-1>", lambda _: self._copy(text))
        self.said.tag_bind(link, "<Enter>", lambda _: self.said.config(cursor=HAND))
        self.said.tag_bind(link, "<Leave>", lambda _: self.said.config(cursor="arrow"))
        self.said.delete(f"{KEEP * 2 + 1}.0", "end")
        self.said.see("1.0")

    def _copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.told.config(text="Copied")
        self.root.after(1500, lambda: self.told.config(text=""))

    @staticmethod
    def _reading_only(event):
        copying = event.state & (0x4 | 0x8) and event.keysym.lower() in ("c", "a")
        return None if copying or event.keysym in ("Up", "Down", "Prior", "Next", "Home", "End", "Tab") else "break"

    # ---------- Drawing ----------
    def _redraw(self):
        view = self.state.view()
        listening = view.step == "listening"
        if listening:
            self.levels.appendleft(self.loud)
        self.loud = 0.0
        moving = listening or view.step == "converting"
        now = (view, self.state.connection, self.state.battery, self.state.note(), self.head.winfo_width(),
               self.settings["model"], self.state.model, self.state.download, self.state.cancelled)  # fmt: skip
        if now == self.drawn and not moving:
            return  # nothing changed, so use no power
        self.drawn = now
        self._show_model()
        c, px, width = self.head, self.px, self.head.winfo_width()
        c.delete("all")
        self.clickable = {"button": view.button, "link": self.state.note()[1]}
        if not any(self.clickable.values()):
            c.config(cursor="")
        c.create_image(px(42), px(48), image=self.light[view.light])
        wide = width - px(78) - px(20)
        title = c.create_text(px(78), px(26), text=view.title, anchor="nw", fill=SILK, font=self.font(21), width=wide)
        if listening:
            passed = int(self.state.now() - self.state.since)
            c.create_text(width - px(24), px(26), text=f"{passed // 60}:{passed % 60:02}", anchor="ne", fill=SILK, font=self.font(21))
        below = c.bbox(title)[3] + px(3)
        hint = c.create_text(px(78), below, text=view.hint, anchor="nw", fill=DIM, font=self.font(12), width=wide)
        if view.part is not None:
            y, full = c.bbox(hint)[3] + px(12), px(78) + wide * view.part
            c.create_rectangle(px(78), y - px(2), px(78) + wide, y + px(2), fill=TRACE, width=0)
            c.create_rectangle(px(78), y - px(2), full, y + px(2), fill=GOLD, width=0)
            self._button(view.button, y + px(13))
        elif view.button:
            self._button(view.button, px(118))
        else:
            self._path(view, width)
        self._device(width)

    def _path(self, view, width):
        """The way of your voice: a copper trace with three pads. Your voice runs along it while you talk."""
        c, px = self.head, self.px
        y, left, right = px(130), px(42), width - px(42)
        at = [left, (left + right) // 2, right]
        done = STEPS.index(view.step) if view.step else -1
        for i in (0, 1):
            c.create_rectangle(at[i], y - px(2), at[i + 1], y + px(2), fill=GOLD if done == 2 else TRACE, width=0)
        gap = px(16)
        if view.step == "listening":
            step = (at[1] - at[0] - 2 * gap) / self.levels.maxlen
            for i, level in enumerate(self.levels):
                x, tall = at[0] + gap + i * step, px(2) + level * px(20)
                c.create_rectangle(x, y - tall, x + max(1, step - 1), y + tall, fill=GOLD, width=0)
        elif view.step == "converting":
            c.create_rectangle(at[0], y - px(2), at[1], y + px(2), fill=GOLD, width=0)
            room, dash = at[2] - at[1] - 2 * gap, px(34)
            x = at[1] + gap + (self.state.now() * 0.9 % 1) * (room - dash)
            c.create_rectangle(x, y - px(2), x + dash, y + px(2), fill=GOLD, width=0)
        for i, name in enumerate(("Your voice", "Converting", "Typed")):
            c.create_image(at[i], y, image=self.pad[i <= done])
            c.create_text(at[i] + (px(-12), 0, px(12))[i], y + px(26), text=name, anchor=("nw", "n", "ne")[i],
                          fill=SILK if i == done else DIM, font=self.font(10))  # fmt: skip

    def _button(self, text, y):
        c, px, x = self.head, self.px, self.px(78)
        quiet = text == "Cancel"  # gold is for what helps you to go on
        words = c.create_text(x + px(16), y + px(7), text=text, anchor="nw", fill=SILK if quiet else INK,
                              font=self.font(12, weight="bold"), tags="button")  # fmt: skip
        box = c.bbox(words)
        back = c.create_rectangle(x, y, box[2] + px(16), box[3] + px(7), fill=MASK if quiet else GOLD,
                                  outline=DIM if quiet else GOLD, width=max(1, px(1)), tags="button")  # fmt: skip
        c.tag_lower(back, words)

    def _device(self, width):
        c, px, state = self.head, self.px, self.state
        y = px(HEAD - 26)
        words = {"USB": "Connected by USB cable", "Bluetooth": "Connected by Bluetooth"}.get(state.connection, "Mic not connected")
        note, link = state.note()
        c.create_text(px(24), y, text=note or words, anchor="w", fill=SILK if state.connected else DIM, font=self.font(12))
        if link:
            c.create_text(width - px(24), y, text=link, anchor="e", fill=GOLD, font=self.font(12, weight="bold"), tags="link")
        if not state.connected:
            return
        if state.battery is None:
            c.create_text(width - px(24), y, text="USB power", anchor="e", fill=DIM, font=self.font(12))
            return
        words = c.create_text(width - px(24), y, text=f"{state.battery}%", anchor="e", fill=SILK, font=self.font(12))
        right, high, wide = c.bbox(words)[0] - px(10), px(6), px(26)
        low = state.battery <= 15
        c.create_rectangle(right - wide, y - high, right, y + high, outline=SILK, width=max(1, px(1)))
        c.create_rectangle(right, y - px(3), right + px(3), y + px(3), fill=SILK, width=0)
        full = max(px(2), (wide - px(4)) * state.battery / 100)
        c.create_rectangle(right - wide + px(2), y - high + px(2), right - wide + px(2) + full, y + high - px(2) + 1,
                           fill=LIGHTS["red" if low else "green"], width=0)  # fmt: skip

    # ---------- Running ----------
    def run(self, minimised=False):
        self.core.start()
        if minimised:
            self.root.iconify()
        else:
            self.root.deiconify()
        self._tick()
        try:
            self.root.mainloop()
        finally:  # also after Quit in the menu of a Mac
            self.core.stop()

    def close(self):
        self.root.withdraw()  # the rest may take a moment
        self.root.update_idletasks()
        self.root.quit()
