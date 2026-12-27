"""The app window. Its top is a signal with a round button in it, like the one on the mic. Below are your last texts."""

import queue
import sys
import tkinter as tk

import settings as files
import style
from chooser import Chooser
from page import Choice, Setting, paint_title_bar
from paper import Paper
from pictures import disc, mix, ring
from settings_page import SettingsPage
from state import FAULT, NONE, State
from style import COLOURS, FONT, LIGHTS, TEXT_FONT

LANGUAGES = {"auto": "Automatic", "en": "English", "hi": "Hindi"}
SIGNS = {"Typed": "\u2713", "Enter pressed": "\u21b5", "New line": "\u2193", "Bullet point": "\u25cf"}  # on the round button

WIDTH, HEAD, TOP, FRAME_MS = 430, 312, 44, 33
AROUND, RING, CAP = 66, 54, 42  # the round button: how far its light reaches, its ring, and the button itself
LEVELS, TURNS = 14, 30  # pictures for how loud you are, and for one turn of the ring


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
        self.loud = self.level = 0.0
        self.chooser = self.options = self.sign = self.tray = self.paper = None
        root.title(files.NAME)
        root.geometry(f"{self.px(WIDTH)}x{self.px(680)}")
        root.minsize(self.px(WIDTH), self.px(560))
        style.choose(self.valid("colour", COLOURS))
        self._build()
        self.core = core_factory(lambda event, value: self.news.put((event, value)))
        self.actions = {
            "Restart Bluetooth": self.core.restart_bluetooth,
            "Cancel": self.core.cancel_download,
            "Download": self.core.download,
        }
        root.protocol("WM_DELETE_WINDOW", self.close_window)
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
    def _build(self):
        root, px, c = self.root, self.px, style.now
        self.drawn = None
        self.pictures = {}  # made when they are needed, and kept
        root.configure(bg=c.page)
        self.icon = disc(64, [(31, 1.2, c.signal.back, 1), (23, 1.2, "#FFFFFF", 1), (9, 1.2, LIGHTS["green"], 1)], c.signal.back)
        for x in range(64):
            for y in range(64):
                if (x - 31.5) ** 2 + (y - 31.5) ** 2 > 31.5**2:
                    self.icon.transparency_set(x, y, True)
        root.iconphoto(True, self.icon)

        self.head = tk.Canvas(root, height=px(HEAD), bg=c.signal.back, highlightthickness=0)
        self.head.pack(fill="x")
        self.head.bind("<Configure>", lambda _: self._redraw())
        self.clickable = {}  # what the button and the link in the picture do now
        for tag in ("button", "link"):
            self.head.tag_bind(tag, "<Button-1>", lambda _, tag=tag: self.actions[self.clickable[tag]]())
            self.head.tag_bind(tag, "<Enter>", lambda _: self.head.config(cursor=style.HAND))
            self.head.tag_bind(tag, "<Leave>", lambda _: self.head.config(cursor=""))

        below = tk.Frame(root, bg=c.page, padx=px(24), pady=px(12))
        below.pack(side="bottom", fill="x")
        below.columnconfigure((0, 1), weight=1, uniform="half")
        Choice(below, self, "Language you speak", LANGUAGES, self.valid("language", LANGUAGES),
               lambda v: self.settings.__setitem__("language", v)).grid(row=0, column=0, sticky="w")  # fmt: skip
        more = Setting(below, self, "Speech model, colour and more", self.show_settings)
        more.label.config(text="Settings")
        more.grid(row=0, column=1, sticky="w")
        tk.Frame(root, bg=c.line, height=max(1, px(1))).pack(side="bottom", fill="x")

        self.paper = Paper(self, self.paper and self.paper.said)
        self.paper.pack(fill="both", expand=True)

    def recolour(self, name):
        """Builds everything again in another colour, at the same place and with the same texts."""
        self.settings["colour"] = name
        style.choose(name)
        part = self.options.part if self.options and self.options.winfo_exists() else None
        shown = bool(self.sign)
        for child in self.root.winfo_children():
            child.destroy()
        self._build()
        self._paint_title_bar()
        if shown:
            self._make_sign()
        self._redraw()
        if part:
            self.options = SettingsPage(self, part)

    def _paint_title_bar(self):
        colours = style.signal(self.state.view().light)
        paint_title_bar(self.root, colours.back, colours.text)

    def valid(self, name, options):
        if self.settings[name] not in options:
            self.settings[name] = self.settings.DEFAULTS[name]
        return self.settings[name]

    def choose_model(self):
        if self.chooser and self.chooser.winfo_exists():
            self.chooser.lift()
        else:
            self.chooser = Chooser(self)

    def show_settings(self):
        if self.options and self.options.winfo_exists():
            self.options.lift()
        else:
            self.options = SettingsPage(self)

    def show_tray(self):
        if self.tray:
            self.tray.show(self.settings["stay"])

    def _make_sign(self):
        from sign import Sign

        self.sign = Sign(self)

    def _show_sign(self):
        """Only while you work in another window. The app window shows the same."""
        view = self.state.view()
        busy = view.step in ("listening", "converting") or view.light == FAULT and self.state.connected
        if not (busy and self.settings["sign"]) or self.core.in_front:
            self.sign.hide()
        else:
            self.sign.show(view.light, view.title, self._passed() if view.step == "listening" else "" if view.step else view.hint)

    # ---------- What happens ----------
    def in_front(self, yes):
        self.core.in_front = yes

    def _tick(self):
        while not self.news.empty():
            event, value = self.news.get()
            if event == "tray":
                self.open_window() if value == "open" else self.close()
                continue
            if event == "level":
                self.loud = max(self.loud, value)
                continue
            self.state.on(event, value)
            if event == "text":
                self.paper.add(value[0])
        self._redraw()
        if self.sign:
            self._show_sign()
        self.root.after(FRAME_MS, self._tick)

    def _passed(self):
        seconds = int(self.state.now() - self.state.since)
        return f"{seconds // 60}:{seconds % 60:02}"

    # ---------- Drawing ----------
    def _picture(self, *name):
        """name: what it is, how far or how loud, the light in the middle, and the background"""
        if name not in self.pictures:
            kind, much, lamp, back = name
            px, size, r = self.px, self.px(2 * AROUND), self.px(CAP)
            if kind == "light":  # around the button while you talk
                reach = r + (self.px(AROUND - 1) - r) * much / (LEVELS - 1)
                self.pictures[name] = disc(size, [(reach, 1.2, "#FFFFFF", 0.3), (r, 1.2, "#FFFFFF", 1)], back)
            else:
                layers = [(r, 1.2, "#FFFFFF", 0.35 if lamp == NONE else 1)]
                if lamp not in (NONE, ""):
                    layers += [(px(15), px(10), LIGHTS[lamp], 0.3), (px(9), 1.2, LIGHTS[lamp], 1)]
                start, part = (0, much / 100) if kind == "part" else (much / TURNS, 0.28)
                self.pictures[name] = ring(size, layers, px(RING), px(5), start, part, "#FFFFFF", mix(back, "#FFFFFF", 0.25), back)
        return self.pictures[name]

    def _redraw(self):
        state, view = self.state, self.state.view()
        listening, converting = view.step == "listening", view.step == "converting"
        self.level = max(self.loud, self.level * 0.8) if listening else 0.0  # up at once, and slowly down
        self.loud = 0.0
        note, link = state.note()
        now = (view, state.connection, state.battery, note, link, self.head.winfo_width(), self.settings["model"], self.settings["write"],
               state.model, state.download, state.cancelled, self._passed() if listening else "",
               round(self.level * (LEVELS - 1)), int(state.now() * TURNS * 0.9) % TURNS if converting else 0)  # fmt: skip
        if now == self.drawn:
            return  # nothing changed, so use no power
        self.drawn = now
        for page in (self.options, self.chooser):
            if page and page.winfo_exists():
                page.refresh()
        c, px, width, colours = self.head, self.px, self.head.winfo_width(), style.signal(view.light)
        if c.cget("bg") != colours.back:
            c.config(bg=colours.back)
            self._paint_title_bar()
        c.delete("all")
        self.clickable = {"button": view.button, "link": link}
        if not any(self.clickable.values()):
            c.config(cursor="")
        self._device(width, colours, note, link)

        # First the words, to know how high they are. Then all of it goes to the middle.
        title = c.create_text(0, 0, text=view.title, anchor="n", justify="center", fill=colours.text, font=self.font(22), width=width - px(48))
        if self._height(title) > px(45):
            c.itemconfig(title, font=self.font(17))
        hint = c.create_text(0, 0, text=view.hint, anchor="n", justify="center", fill=colours.quiet, font=self.font(12), width=width - px(56))
        round_, high, low = px(2 * AROUND), self._height(title), self._height(hint)
        all_ = round_ + px(8) + high + px(2) + low + (px(12 + 33) if view.button else 0)
        y = px(TOP) + max(0, (px(HEAD - TOP) - max(all_, px(196))) // 2)
        self._round_button(view, width // 2, y + round_ // 2, colours, now[-3:])
        y += round_ + px(8)
        c.coords(title, width // 2, y)
        c.coords(hint, width // 2, y + high + px(2))
        if view.button:
            self._button(view.button, width // 2, y + high + px(2) + low + px(12), colours)

    def _height(self, item):
        box = self.head.bbox(item)
        return box[3] - box[1] if box else 0

    def _round_button(self, view, x, y, colours, moving):
        c, back = self.head, colours.back
        passed, level, turn = moving
        ink, font = style.COLOURS["blue"].ink, self.font(26, TEXT_FONT, "bold")
        if view.step == "listening":
            picture, inside, ink, font = self._picture("light", level, "", back), passed, back, self.font(20)
        elif view.part is not None:
            picture, inside, font = self._picture("part", round(view.part * 100), "", back), f"{view.part:.0%}", self.font(16)
        else:
            inside = SIGNS.get(view.title, "!" if view.light == FAULT else "")
            lamp = "" if inside else view.light
            picture = self._picture("turn", turn, lamp, back) if view.step == "converting" else self._picture("part", 0, lamp, back)
        c.create_image(x, y, image=picture)
        c.create_text(x, y, text=inside, fill=LIGHTS["green"] if inside == "\u2713" else ink, font=font)

    def _button(self, text, x, y, colours):
        c, px = self.head, self.px
        quiet = text == "Cancel"  # the bright one is for what helps you to go on
        words = c.create_text(x, y + px(7), text=text, anchor="n", fill=colours.text if quiet else colours.back,
                              font=self.font(12, weight="bold"), tags="button")  # fmt: skip
        box = c.bbox(words)
        back = c.create_rectangle(box[0] - px(18), y, box[2] + px(18), box[3] + px(7), fill=colours.back if quiet else colours.text,
                                  outline=colours.quiet if quiet else colours.text, width=max(1, px(1)), tags="button")  # fmt: skip
        c.tag_lower(back, words)

    def _device(self, width, colours, note, link):
        """The line at the top: how the mic is connected, and its battery."""
        c, px, state, y = self.head, self.px, self.state, self.px(24)
        words = {"USB": "USB cable", "Bluetooth": "Bluetooth"}.get(state.connection, "Mic not connected")
        c.create_text(px(24), y, text=note or words, anchor="w", fill=colours.quiet, font=self.font(12))
        if link:
            c.create_text(width - px(24), y, text=link, anchor="e", fill=colours.text, font=self.font(12, weight="bold"), tags="link")
        if state.battery is None:
            return
        words = c.create_text(width - px(24), y, text=f"{state.battery}%", anchor="e", fill=colours.quiet, font=self.font(12))
        right, high, wide = c.bbox(words)[0] - px(10), px(6), px(26)
        c.create_rectangle(right - wide, y - high, right, y + high, outline=colours.quiet, width=max(1, px(1)))
        c.create_rectangle(right, y - px(3), right + px(3), y + px(3), fill=colours.quiet, width=0)
        full = max(px(2), (wide - px(4)) * state.battery / 100)
        low = state.battery <= 15 and colours is style.now.signal
        c.create_rectangle(right - wide + px(2), y - high + px(2), right - wide + px(2) + full, y + high - px(2) + 1,
                           fill="#FF7A70" if low else colours.text, width=0)  # fmt: skip

    # ---------- Running ----------
    def run(self, minimised=False):
        self.core.start()
        if sys.platform == "win32":
            from tray import Tray

            self._make_sign()
            self.tray = Tray(lambda what: self.news.put(("tray", what)))
            self.show_tray()
        if minimised and self._hides():
            pass  # only the icon near the clock
        elif minimised:
            self.root.iconify()
        else:
            self.root.deiconify()
        self._paint_title_bar()
        self._tick()
        try:
            self.root.mainloop()
        finally:  # also after Quit in the menu of a Mac
            if self.tray:
                self.tray.close()
            self.core.stop()

    def _hides(self):
        return bool(self.tray and self.tray.window and self.settings["stay"])

    def open_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def close_window(self):
        if self._hides():
            self.root.withdraw()
            self.in_front(False)
        else:
            self.close()

    def close(self):
        self.root.withdraw()  # the rest may take a moment
        self.root.update_idletasks()
        self.root.quit()
