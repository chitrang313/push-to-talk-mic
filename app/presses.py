"""Shows what the button on the mic does: a long bar for holding it, and a dot for each short press."""

import tkinter as tk

import style
from pictures import disc, switch

PRESSES = ((0, "Hold", "Talk"), (1, "Press once", "New line"), (2, "Press twice", "Enter, sends a message"), (3, "Press 3 times", "Bullet point"))


class Presses(tk.Canvas):
    def __init__(self, parent, window):
        c, px = style.now, window.px
        super().__init__(parent, bg=c.page, highlightthickness=0, width=px(360), height=px(34) * len(PRESSES))
        self.dot = disc(px(14), [(px(14) / 2 - 0.5, 1.2, c.link, 1)], c.page)
        self.bar = switch(px(54), px(14), False, c.link, c.link, c.page)
        for i, (times, how, what) in enumerate(PRESSES):
            y = px(34) * i + px(17)
            if times:
                for n in range(times):
                    self.create_image(px(7) + n * px(20), y, image=self.dot)
            else:
                self.create_image(0, y, image=self.bar, anchor="w")
            self.create_text(px(74), y, text=how, anchor="w", fill=c.faint, font=window.font(12))
            self.create_text(px(182), y, text=what, anchor="w", fill=c.ink, font=window.font(13))
