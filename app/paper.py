"""What you said: your last texts, the newest first. Before the first one, it shows how the button works."""

import tkinter as tk

import style
from page import on_click
from presses import Presses
from style import HAND, TEXT_FONT

KEEP = 50
UNDO_SECONDS = 8


class Said:
    """The texts. They are only here, never on the disk."""

    def __init__(self):
        self.texts, self.cleared = [], []

    def add(self, text):
        if not any(map(str.isalnum, text)):
            return  # only a new line
        self.texts = [text, *self.texts][:KEEP]

    def clear(self):
        self.texts, self.cleared = [], self.texts

    def undo(self):
        self.texts, self.cleared = (self.texts + self.cleared)[:KEEP], []

    def forget(self):
        self.cleared = []


class Paper(tk.Frame):
    def __init__(self, window, said=None):
        c, px, font = style.now, window.px, window.font
        super().__init__(window.root, bg=c.page)
        self.window, self.said, self.timer, self.quiet = window, said or Said(), None, None
        self.said.forget()
        top = tk.Frame(self, bg=c.page, padx=px(24), pady=px(14))
        top.pack(fill="x")
        self.title = tk.Label(top, bg=c.page, fg=c.ink, font=font(13, weight="bold"), padx=0, bd=0)
        self.title.pack(side="left")
        self.clear = self._link(top, self._clear_or_undo)
        self.copy_all = self._link(top, lambda: self._copy("\n".join(reversed(self.said.texts))))
        self.told = tk.Label(top, text="", bg=c.page, fg=c.faint, font=font(10))
        self.told.pack(side="right")

        self.help = tk.Frame(self, bg=c.page, padx=px(24))
        Presses(self.help, window).pack(anchor="w")
        tk.Label(self.help, text="Click where you want the text first. You can also say \u201cnew line\u201d or \u201cbullet point\u201d while you talk.",
                 bg=c.page, fg=c.faint, font=font(11), justify="left", wraplength=px(370), bd=0, padx=0).pack(anchor="w", pady=(px(10), 0))  # fmt: skip
        self.text = tk.Text(self, bg=c.page, fg=c.ink, font=font(12, TEXT_FONT), wrap="word", relief="flat", bd=0,
                            highlightthickness=0, padx=px(24), pady=0, cursor="arrow", spacing3=px(2),
                            selectbackground=c.signal.back, selectforeground=c.signal.text, height=1)  # fmt: skip
        self.text.tag_config("copy", foreground=c.link, font=font(10), spacing3=px(14))
        self.text.tag_config("empty", foreground=c.faint)
        self.text.bind("<Key>", self._reading_only)
        self.show()

    def destroy(self):
        for timer in (self.timer, self.quiet):
            if timer:
                self.after_cancel(timer)
        super().destroy()

    def _link(self, parent, action):
        c = style.now
        link = tk.Label(parent, bg=c.page, fg=c.link, font=self.window.font(12), cursor=HAND, padx=self.window.px(4), pady=0, bd=0,
                        highlightthickness=1, highlightbackground=c.page, highlightcolor=c.link)  # fmt: skip
        link.pack(side="right", padx=(self.window.px(8), 0))
        on_click(link, lambda: link.cget("text") and action())
        return link

    def add(self, text):
        self.said.add(text)
        self.show()

    def show(self):
        said, box = self.said, self.text
        empty = not said.texts and not said.cleared
        self.title.config(text="How it works" if empty else "What you said")
        self.help.pack(fill="both", expand=True) if empty else self.help.pack_forget()
        box.pack_forget() if empty else box.pack(fill="both", expand=True, pady=(0, self.window.px(8)))
        for link, words in ((self.clear, "Undo" if said.cleared else "Clear" if said.texts else ""),
                            (self.copy_all, "Copy all" if len(said.texts) > 1 else "")):  # fmt: skip
            link.config(text=words, takefocus=bool(words), cursor=HAND if words else "")
        for tag in box.tag_names():
            if tag.startswith("copy "):
                box.tag_delete(tag)
        box.delete("1.0", "end")
        if not said.texts:
            box.insert("end", "Cleared.", "empty")
        for i, text in enumerate(said.texts):
            tag = f"copy {i}"
            box.insert("end", text + "\n", (), "Copy", ("copy", tag), "\n", ("copy",))
            box.tag_bind(tag, "<Button-1>", lambda _, text=text: self._copy(text))
            box.tag_bind(tag, "<Enter>", lambda _: box.config(cursor=HAND))
            box.tag_bind(tag, "<Leave>", lambda _: box.config(cursor="arrow"))
        box.config(cursor="arrow")
        box.see("1.0")

    def _clear_or_undo(self):
        """Clear is easy to hit by accident, so for a few seconds you can take it back."""
        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None
        if self.said.cleared:
            self.said.undo()
        else:
            self.said.clear()
            self.timer = self.after(UNDO_SECONDS * 1000, self._forget)
        self.show()

    def _forget(self):
        self.timer = None
        self.said.forget()
        self.show()

    def _copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.told.config(text="Copied")
        if self.quiet:
            self.after_cancel(self.quiet)
        self.quiet = self.after(1500, lambda: self.told.config(text=""))

    @staticmethod
    def _reading_only(event):
        copying = event.state & (0x4 | 0x8) and event.keysym.lower() in ("c", "a")
        return None if copying or event.keysym in ("Up", "Down", "Prior", "Next", "Home", "End", "Tab") else "break"
