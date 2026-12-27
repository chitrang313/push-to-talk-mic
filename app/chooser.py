"""The page where you choose a speech model."""

import tkinter as tk

from model import MODELS, best_model, graphics_memory
from style import DIM, GOLD, HAND, INK, MASK, SILK, TRACE


class Chooser(tk.Toplevel):
    def __init__(self, window):
        super().__init__(window.root, bg=MASK)
        self.window, self.shown = window, None
        px, font = window.px, window.font
        self.withdraw()
        self.title("Speech model")
        self.resizable(False, False)
        self.transient(window.root)
        memory = graphics_memory()
        here = f"This computer has {memory:.0f} GB of graphics memory." if memory >= 1 else "This computer has no strong graphics card."
        self._text(self, "It turns your voice into text, on your own computer. " + here, DIM, 12).pack(anchor="w", padx=px(24), pady=px(16))
        self.rows = {key: self._row(key, model, key == best_model(memory)) for key, model in MODELS.items()}
        for key in ("<Escape>", "<Control-w>", "<Command-w>") if window.is_mac else ("<Escape>",):
            self.bind(key, lambda _: self.destroy())
        self.refresh()
        self.update_idletasks()
        root = window.root
        self.geometry(f"+{root.winfo_rootx() + (root.winfo_width() - self.winfo_reqwidth()) // 2}+{root.winfo_rooty() + px(24)}")
        self.deiconify()
        self.focus_set()
        self.bind("<FocusIn>", lambda _: window.in_front(True))
        self.bind("<FocusOut>", lambda _: window.in_front(False))

    def _text(self, parent, text, colour, size, **options):
        return tk.Label(parent, text=text, bg=MASK, fg=colour, font=self.window.font(size, **options), justify="left",
                        wraplength=self.window.px(430), padx=0, pady=0, bd=0)  # fmt: skip

    def _row(self, key, model, best):
        px = self.window.px
        tk.Frame(self, bg=TRACE, height=max(1, px(1))).pack(fill="x", padx=px(24))
        row = tk.Frame(self, bg=MASK, padx=px(24), pady=px(14))
        row.pack(fill="x")
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, minsize=px(110))  # so the page keeps its width when a button changes
        title = tk.Frame(row, bg=MASK)
        title.grid(row=0, column=0, sticky="w")
        self._text(title, model.name, SILK, 15).pack(side="left")
        if best:
            self._text(title, "Best for this computer", GOLD, 11).pack(side="left", padx=px(12), anchor="s")
        self._text(row, model.about, DIM, 12).grid(row=1, column=0, sticky="w")
        self._scores(row, model).grid(row=2, column=0, sticky="w", pady=(px(8), px(2)))
        size = self._text(row, "", DIM, 11)
        size.grid(row=3, column=0, columnspan=2, sticky="w")
        action = tk.Label(row, bg=MASK, font=self.window.font(12, weight="bold"), padx=px(14), pady=px(6), bd=0, highlightthickness=max(1, px(1)))
        action.grid(row=0, column=1, rowspan=2, sticky="ne", padx=(px(12), 0))
        for event in ("<Button-1>", "<space>", "<Return>"):
            action.bind(event, lambda _: self._act(key))
        bar = tk.Frame(row, bg=TRACE, height=px(4))
        full = tk.Frame(bar, bg=GOLD)
        return action, bar, full, size

    def _scores(self, row, model):
        """Three pads for each quality. More gold is better."""
        px, window = self.window.px, self.window
        board = tk.Canvas(row, bg=MASK, highlightthickness=0, height=px(18), width=px(290))
        x, r, y = 0, px(4), px(9)
        for name, score in (("Speed", model.speed), ("English", model.english), ("Hindi", model.hindi)):
            words = board.create_text(x, y, text=name, anchor="w", fill=SILK, font=window.font(11))
            x = board.bbox(words)[2] + px(8)
            for i in range(3):
                board.create_image(x + r, y, image=window.dot[i < score])
                x += px(12)
            x += px(12)
        board.config(width=x)
        return board

    # ---------- What a row can do now ----------
    def _status(self, key):
        """(what the button says, how much is downloaded or None)"""
        state = self.window.state
        chosen = self.window.settings["model"] == key
        if state.download is not None and state.wanted == key and chosen:
            return ("Download" if state.cancelled else "Cancel"), state.download
        if chosen and state.model != key:
            return "Loading", None
        if state.model == key:
            return ("In use" if chosen else "Use"), None
        return ("Use" if MODELS[key].find() else "Download"), None

    def refresh(self):
        now = {key: self._status(key) for key in self.rows}
        if now == self.shown:
            return
        self.shown = now
        for key, (text, part) in now.items():
            action, bar, full, size = self.rows[key]
            model = MODELS[key]
            place = "to download" if text in ("Download", "Cancel") else "on this computer"
            size.config(text=f"{model.mb} MB {place}. Uses {model.graphics} GB of graphics memory.")
            strong, clickable = text in ("Use", "Download"), text not in ("In use", "Loading")
            edge = GOLD if strong else DIM if clickable else MASK
            action.config(text=text, bg=GOLD if strong else MASK, fg=INK if strong else SILK if clickable else GOLD,
                          highlightbackground=edge, highlightcolor=SILK if clickable else MASK,
                          cursor=HAND if clickable else "arrow", takefocus=clickable)  # fmt: skip
            if part is None:
                bar.grid_forget()
            else:
                bar.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(self.window.px(10), 0))
                full.place(x=0, y=0, relheight=1, relwidth=part)

    def _act(self, key):
        text = self.shown[key][0]
        if text == "Cancel":
            self.window.core.cancel_download()
        elif text in ("Use", "Download"):
            self.window.core.choose_model(key)
