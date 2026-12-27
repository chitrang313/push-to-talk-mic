"""A small window that belongs to the app window, and the parts that all windows use."""

import sys
import tkinter as tk

import style
from pictures import mix, rgb, switch
from style import HAND


def paint_title_bar(window, back, text):
    """The bar with the name gets the same colour as the window. Windows 11 can do that, others ignore it."""
    if sys.platform == "win32":
        import ctypes

        for what, colour in ((35, back), (36, text)):
            r, g, b = rgb(colour)
            value = ctypes.c_int(r | g << 8 | b << 16)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(window.frame(), 16)), what, ctypes.byref(value), 4)


def on_click(label, action):
    """Works with the mouse and with the keyboard."""
    for event in ("<Button-1>", "<space>", "<Return>"):
        label.bind(event, lambda _: action())


class Setting(tk.Frame):
    """Its name and its value. A click opens something. It looks the same on Windows and Mac."""

    def __init__(self, parent, window, name, open_it):
        c = style.now
        super().__init__(parent, bg=c.page)
        tk.Label(self, text=name, bg=c.page, fg=c.faint, font=window.font(10), bd=0, padx=1).pack(anchor="w")
        self.label = tk.Label(self, bg=c.page, fg=c.ink, font=window.font(13), cursor=HAND, takefocus=1, bd=0, padx=0,
                              highlightthickness=1, highlightbackground=c.page, highlightcolor=c.link)  # fmt: skip
        self.label.pack(anchor="w")
        on_click(self.label, open_it)
        self.label.bind("<Down>", lambda _: open_it())

    def say(self, text):
        self.label.config(text=text + "  \u25be")


class Choice(Setting):
    """A setting with a small menu."""

    def __init__(self, parent, window, name, options, value, chosen, extra=()):
        super().__init__(parent, window, name, self.open)
        self.options, self.chosen = options, chosen
        c = style.now
        self.menu = tk.Menu(self, tearoff=False, font=window.font(12), bg=c.page, fg=c.ink, activebackground=c.signal.back,
                            activeforeground=c.signal.text)  # fmt: skip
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


class Page(tk.Toplevel):
    def __init__(self, window, title):
        super().__init__(window.root, bg=style.now.page)
        self.window, self.px, self.font = window, window.px, window.font
        self.withdraw()
        self.title(title)
        self.resizable(False, False)
        self.transient(window.root)
        for key in ("<Escape>", "<Control-w>", "<Command-w>") if window.is_mac else ("<Escape>",):
            self.bind(key, lambda _: self.destroy())

    def open(self):
        """Shows it over the app window, once everything is in it."""
        self.update_idletasks()
        root = self.window.root
        left = root.winfo_rootx() + (root.winfo_width() - self.winfo_reqwidth()) // 2
        self.geometry(f"+{max(0, left)}+{root.winfo_rooty() + self.px(24)}")
        paint_title_bar(self, style.now.page, style.now.ink)
        self.deiconify()
        self.focus_set()
        self.bind("<FocusIn>", lambda _: self.window.in_front(True))
        self.bind("<FocusOut>", lambda _: self.window.in_front(False))

    def text(self, parent, text, colour=None, size=12, wide=430, **options):
        return tk.Label(parent, text=text, bg=style.now.page, fg=colour or style.now.faint, font=self.font(size, **options),
                        justify="left", wraplength=self.px(wide), padx=0, pady=0, bd=0)  # fmt: skip

    def row(self, parent=None):
        """The next part of the page. A thin line keeps it apart from the one above."""
        px, parent = self.px, parent or self
        if parent.pack_slaves():
            tk.Frame(parent, bg=style.now.line, height=max(1, px(1))).pack(fill="x", padx=px(24))
        row = tk.Frame(parent, bg=style.now.page, padx=px(24), pady=px(14))
        row.pack(fill="x")
        return row

    def switch(self, parent, title, hint, value, change):
        """A line with a switch at the right."""
        c, px, on = style.now, self.px, [bool(value)]
        pictures = [switch(px(38), px(22), state, c.link if state else mix(c.page, c.faint, 0.5), c.page, c.page) for state in (False, True)]
        line = tk.Frame(parent, bg=c.page, pady=px(6))
        line.pack(fill="x")
        line.columnconfigure(0, weight=1)
        name = self.text(line, title, c.ink, 13, wide=340)
        name.grid(row=0, column=0, sticky="w")
        knob = tk.Label(line, image=pictures[on[0]], bg=c.page, cursor=HAND, takefocus=1, bd=0, padx=2, pady=2,
                        highlightthickness=1, highlightbackground=c.page, highlightcolor=c.link)  # fmt: skip
        knob.pictures = pictures
        knob.grid(row=0, column=1, rowspan=2, padx=(px(16), 0))
        if hint:
            self.text(line, hint, size=11, wide=340).grid(row=1, column=0, sticky="w", pady=(px(2), 0))

        def turn():
            on[0] = not on[0]
            knob.config(image=pictures[on[0]])
            change(on[0])

        on_click(knob, turn)
        name.config(cursor=HAND)
        name.bind("<Button-1>", lambda _: turn())
        return knob
