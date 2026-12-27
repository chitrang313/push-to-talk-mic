"""The app window, with a real window that stays hidden."""

import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP = Path(__file__).parents[1]
sys.path.insert(0, str(APP))

import style
import window
from core import SAVED
from model import MODELS
from settings import Settings
from state import FAULT, MIC_FAULTS, View


class WindowTest(unittest.TestCase):
    def make(self, **settings):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = Settings(Path(folder.name) / "settings.json")
        self.settings.values.update(settings)
        self.window = window.Window(self.settings, lambda tell: mock.Mock(in_front=False))
        self.addCleanup(style.choose, "blue")
        self.addCleanup(self.window.root.destroy)
        self.window.root.update_idletasks()

    def draw(self):
        """Draws the top of the window, and gives the place of every text in it."""
        head = self.window.head
        with mock.patch.object(head, "winfo_width", return_value=self.window.px(window.WIDTH)):
            self.window.drawn = None
            self.window._redraw()
        return {head.itemcget(i, "text"): head.bbox(i) for i in head.find_all() if head.type(i) == "text" and head.itemcget(i, "text")}

    def check(self, view):
        px, texts = self.window.px, self.draw()
        order = [texts[text] for text in (view.title, view.hint, view.button) if text]
        self.assertTrue(order, view)
        for above, below in zip(order, order[1:]):
            self.assertLessEqual(above[3], below[1] + px(4))
        for left, top, right, bottom in texts.values():
            self.assertTrue(left >= px(8) and right <= px(window.WIDTH - 8) and top >= 0 and bottom <= px(window.HEAD - 4))
        round_button = self.window.head.bbox(next(i for i in self.window.head.find_all() if self.window.head.type(i) == "image"))
        self.assertGreaterEqual(round_button[1], px(window.TOP - 4))
        self.assertLessEqual(round_button[3], order[0][1] + px(2))

    def test_every_problem_fits(self):
        self.make()
        source = "".join((APP / name).read_text("utf-8") for name in ("core.py", "model.py", "speech.py", "keyboard.py"))
        news = re.findall(r'\("([A-Z][^"]+)",\s*"([^"]+)"\)', source) + list(MIC_FAULTS.values())
        self.assertGreater(len(news), 6)
        news += [(title, "This app was in front. " + SAVED) for title, _ in news]
        news += [(f"{model.name} does not work on this computer", "The app goes on with Small.") for model in MODELS.values()]
        news.append(("Allow the app to type", "Open System Settings, Privacy & Security, Accessibility, and switch on Push-to-talk mic. " + SAVED))
        for title, hint in news:
            view = View(FAULT, title, hint)
            with self.subTest(title), mock.patch.object(self.window.state, "view", return_value=view):
                self.check(view)

    def test_every_situation_fits(self):
        self.make()
        state = self.window.state
        for events in (
            (("activity", "starting"), ("download", ("medium", 0.07))), (("connection", "USB"),), (("no model", ("medium", 1.0)),),
            (("download", None), ("activity", "ready"), ("status", ("OK", 4.2))), (("activity", "listening"),), (("activity", "converting"),),
            (("text", ("Hello", 12.3)), ("activity", "typed")), (("activity", "line"),), (("activity", "approve"),),
            (("connection", "searching"),), (("asleep", None),), (("connection", "bluetooth stuck"),), (("connection", "other mic"),), (("connection", "no bluetooth"),),
        ):  # fmt: skip
            for event, value in events:
                state.on(event, value)
            with self.subTest(events), mock.patch.object(state, "note", return_value=("", "")) if state.connected else mock.MagicMock():
                self.check(state.view())

    def test_another_colour_keeps_everything_else(self):
        self.make()
        for text in ("one", "two"):
            self.window.paper.add(text)
        self.window.paper.clear.focus_set()
        for name, colours in style.COLOURS.items():
            with self.subTest(name):
                with mock.patch("window.paint_title_bar") as bar:
                    self.window.recolour(name)
                bar.assert_called_with(self.window.root, colours.signal.back, colours.signal.text)
                self.draw()
                self.assertEqual((self.settings["colour"], self.window.head.cget("bg")), (name, colours.signal.back))
                self.assertEqual(self.window.paper.said.texts, ["two", "one"])
        with mock.patch("page.Page.focus_set"), mock.patch("page.Page.deiconify"):
            self.window.show_settings()
            self.window.options.turn_to("App")
            self.window.recolour("plum")
            self.assertEqual((self.window.options.part, self.window.options.cget("bg")), ("App", style.COLOURS["plum"].page))

    def test_the_colour_is_remembered(self):
        self.make(colour="green")
        self.assertEqual(self.window.head.cget("bg"), style.COLOURS["green"].signal.back)

    def test_an_unknown_colour_in_the_settings(self):
        self.make(colour="pink")
        self.assertEqual(self.settings["colour"], "blue")

    def test_only_a_new_line_is_not_a_text(self):
        self.make()
        for text in ("", "•", "• Milk"):
            self.window.paper.add(text)
        self.assertEqual(self.window.paper.said.texts, ["• Milk"])


if __name__ == "__main__":
    unittest.main()
