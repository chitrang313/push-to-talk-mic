"""The page where you choose a speech model."""

import tkinter as tk

import style
from model import MODELS, best_model, graphics_memory
from page import Page, on_click
from pictures import disc
from style import HAND


class Chooser(Page):
    def __init__(self, window):
        super().__init__(window, "Speech model")
        self.shown = None
        px, c = self.px, style.now
        self.dots = [disc(px(12), [(px(4), 1.2, colour, 1)], c.page) for colour in (c.line, c.link)]
        memory = graphics_memory()
        here = f"This computer has {memory:.0f} GB of graphics memory." if memory >= 1 else "This computer has no strong graphics card."
        self.text(self, "It turns your voice into text, on your own computer. " + here).pack(anchor="w", padx=px(24), pady=px(16))
        self.rows = {key: self._row(key, model, key == best_model(memory)) for key, model in MODELS.items()}
        self.refresh()
        self.open()

    def _row(self, key, model, best):
        px, c, row = self.px, style.now, self.row()
        row.columnconfigure(0, weight=1)
        row.columnconfigure(1, minsize=px(110))  # so the page keeps its width when a button changes
        title = tk.Frame(row, bg=c.page)
        title.grid(row=0, column=0, sticky="w")
        self.text(title, model.name, c.ink, 15).pack(side="left")
        if best:
            self.text(title, "Best for this computer", c.link, 11).pack(side="left", padx=px(12), anchor="s")
        self.text(row, model.about, wide=290).grid(row=1, column=0, sticky="w")
        self._scores(row, model).grid(row=2, column=0, sticky="w", pady=(px(8), px(2)))
        size = self.text(row, "", size=11)
        size.grid(row=3, column=0, columnspan=2, sticky="w")
        action = tk.Label(row, bg=c.page, font=self.window.font(12, weight="bold"), padx=px(14), pady=px(6), bd=0, highlightthickness=max(1, px(1)))
        action.grid(row=0, column=1, rowspan=2, sticky="ne", padx=(px(12), 0))
        on_click(action, lambda: self._act(key))
        bar = tk.Frame(row, bg=c.line, height=px(4))
        full = tk.Frame(bar, bg=c.link)
        return action, bar, full, size

    def _scores(self, row, model):
        """Three dots for each quality. More of them in colour is better."""
        px, window = self.window.px, self.window
        board = tk.Canvas(row, bg=style.now.page, highlightthickness=0, height=px(18), width=px(290))
        x, r, y = 0, px(4), px(9)
        for name, score in (("Speed", model.speed), ("English", model.english), ("Hindi", model.hindi)):
            words = board.create_text(x, y, text=name, anchor="w", fill=style.now.ink, font=window.font(11))
            x = board.bbox(words)[2] + px(8)
            for i in range(3):
                board.create_image(x + r, y, image=self.dots[i < score])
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
        self.shown, c = now, style.now
        for key, (text, part) in now.items():
            action, bar, full, size = self.rows[key]
            model = MODELS[key]
            place = "to download" if text in ("Download", "Cancel") else "on this computer"
            size.config(text=f"{model.mb} MB {place}. Uses {model.graphics} GB of graphics memory.")
            strong, clickable = text in ("Use", "Download"), text not in ("In use", "Loading")
            edge = c.link if strong else c.faint if clickable else c.page
            action.config(text=text, bg=c.link if strong else c.page, fg=c.page if strong else c.ink if clickable else c.link,
                          highlightbackground=edge, highlightcolor=c.ink if clickable else c.page,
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
