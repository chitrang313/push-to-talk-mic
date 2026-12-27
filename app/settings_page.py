"""The page with all settings, in three parts."""

import sys
import tkinter as tk

import settings as files
import style
from model import MODELS
from page import Choice, Page, Setting, on_click
from pictures import disc
from presses import Presses
from style import COLOURS, HAND, TEXT_FONT

WAYS = {"auto": "Automatic", "bluetooth": "Bluetooth", "usb": "USB cable"}
WRITE = {"same": "The language I speak", "english": "English"}
PARTS = ("Text", "Button", "App")
MOST_LETTERS = 300  # Whisper only looks at the last 224 pieces of words


class SettingsPage(Page):
    def __init__(self, window, part="Text"):
        super().__init__(window, "Settings")
        px = self.px
        top = tk.Frame(self, bg=style.now.page, padx=px(18), pady=px(12))
        top.pack(fill="x")
        self.names, self.parts = {}, {}
        room = tk.Frame(self, bg=style.now.page)
        room.pack(fill="both")
        for name, fill in zip(PARTS, (self._text, self._button, self._app)):
            label = tk.Label(top, text=name, bg=style.now.page, font=window.font(14), cursor=HAND, takefocus=1, bd=0, padx=px(6),
                             pady=px(4), highlightthickness=1, highlightbackground=style.now.page, highlightcolor=style.now.link)  # fmt: skip
            label.pack(side="left", padx=(0, px(14)))
            on_click(label, lambda name=name: self.turn_to(name))
            self.names[name] = label
            self.parts[name] = tk.Frame(room, bg=style.now.page)
            self.parts[name].grid(row=0, column=0, sticky="nsew")  # all in one place, so the page keeps its size
            fill(self.parts[name])
        self.turn_to(part)
        self.refresh()
        self.open()

    def turn_to(self, name):
        self.part = name
        self.parts[name].tkraise()
        for other, label in self.names.items():
            label.config(fg=style.now.link if other == name else style.now.faint, font=self.font(14, weight="bold" if other == name else "normal"))

    # ---------- Text ----------
    def _text(self, parent):
        window, c, px = self.window, style.now, self.px
        first = self.row(parent)
        first.columnconfigure((0, 1), weight=1, uniform="half")
        self.model = Setting(first, window, "Speech model", window.choose_model)
        self.model.grid(row=0, column=0, sticky="w")
        self.write = Choice(first, window, "Write in", WRITE, window.valid("write", WRITE), self._write_in)
        self.write.grid(row=0, column=1, sticky="w")

        words = self.row(parent)
        self.text(words, "Your words", c.ink, 13).pack(anchor="w")
        self.text(words, "Names and special words, with commas between them. They help in English sentences, not in very short ones.",
                  size=11).pack(anchor="w", pady=(px(2), px(8)))  # fmt: skip
        self.words = tk.Text(words, height=3, width=1, wrap="word", bg=c.page, fg=c.ink, font=self.font(12, TEXT_FONT), relief="flat",
                             bd=0, padx=px(10), pady=px(8), insertbackground=c.ink, highlightthickness=max(1, px(1)),
                             highlightbackground=c.line, highlightcolor=c.link)  # fmt: skip
        self.words.pack(fill="x")
        self.words.insert("1.0", window.settings["words"])
        self.words.bind("<Tab>", lambda event: (event.widget.tk_focusNext().focus(), "break")[1])
        self.words.bind("<KeyRelease>", lambda _: self._keep_words())
        self.words.bind("<Destroy>", lambda _: self._keep_words())
        self.text(words, "For example: Claude, GitHub, commit, push, Ahmedabad", size=11).pack(anchor="w", pady=(px(6), 0))

        rest = self.row(parent)
        self._setting(rest, "spoken", "Understand \u201cnew line\u201d and \u201cbullet point\u201d", "Say it while you talk, and the app makes one.")
        self._setting(rest, "enter", "Press Enter after every text", "A chat message is sent at once. You cannot correct it first.")

    def _write_in(self, way):
        self.window.settings["write"] = way
        self.refresh()
        if way == "english" and not MODELS[self.window.settings["model"]].translates:
            self.window.choose_model()  # only one of them can do it

    def _keep_words(self):
        try:
            words = " ".join(self.words.get("1.0", "end").split())
        except tk.TclError:  # the page is closed
            return
        self.window.settings["words"] = words[:MOST_LETTERS]

    def refresh(self):
        """What can change while the page is open."""
        window, state = self.window, self.window.state
        chosen = window.settings["model"]
        coming = state.download is not None and not state.cancelled and state.wanted == chosen
        self.model.say(MODELS[chosen].name + (f", {state.download:.0%}" if coming else ""))
        way = window.settings["write"]
        self.write.say("English, needs Large" if way == "english" and not MODELS[chosen].translates else WRITE[way])

    # ---------- Button ----------
    def _button(self, parent):
        row = self.row(parent)
        self.text(row, "The button on your mic", style.now.ink, 13).pack(anchor="w", pady=(0, self.px(8)))
        Presses(row, self.window).pack(anchor="w")
        self.text(self.row(parent), "A new line stays in the same message. In most chats, only Enter sends it.\n\n"
                  "While you talk you can also say \u201cnew line\u201d, \u201cnew paragraph\u201d or \u201cbullet point\u201d.").pack(anchor="w")  # fmt: skip

    # ---------- App ----------
    def _app(self, parent):
        window, c, px = self.window, style.now, self.px
        colours = self.row(parent)
        self.text(colours, "Colour", c.ink, 13).pack(anchor="w", pady=(0, px(8)))
        line = tk.Frame(colours, bg=c.page)
        line.pack(anchor="w")
        self.swatches = []
        for key, colour in COLOURS.items():
            chosen = colour is c
            size, r = px(36), px(36) / 2 - 1
            layers = [(r, 1.2, c.ink, 1), (r - px(2), 1.2, c.page, 1)] if chosen else []
            picture = disc(size, [*layers, (r - px(5), 1.2, c.line if key == "dark" else colour.signal.back, 1),
                                  (r - px(6), 1.2, colour.signal.back, 1)], c.page)  # fmt: skip
            self.swatches.append(picture)
            swatch = tk.Label(line, image=picture, text=colour.name, compound="top", bg=c.page, fg=c.ink if chosen else c.faint,
                              font=window.font(11), cursor=HAND, takefocus=1, bd=0, padx=px(4), highlightthickness=1,
                              highlightbackground=c.page, highlightcolor=c.link)  # fmt: skip
            swatch.pack(side="left", padx=(0, px(14)))
            on_click(swatch, lambda key=key: window.recolour(key))

        Choice(self.row(parent), window, "Connect by", WAYS, window.valid("connect", WAYS), self._connect_by,
               [("Use a new mic", window.core.forget_mic)]).pack(anchor="w")  # fmt: skip

        rest = self.row(parent)
        if sys.platform == "win32":
            self._setting(rest, "sign", "Show a small sign over other windows", "While you talk, and when something went wrong.")
            self._setting(rest, "stay", "Keep running when I close the window", "The app stays near the clock. Click its icon to open it.")
        if files.can_autostart:
            self.switch(rest, "Open when the computer starts", "", files.autostarts(), files.set_autostart)

    def _connect_by(self, way):
        self.window.settings["connect"] = way
        self.window.core.reconnect()

    def _setting(self, parent, name, title, hint):
        def change(on):
            self.window.settings[name] = on
            self.window.show_tray()

        self.switch(parent, title, hint, self.window.settings[name], change)
