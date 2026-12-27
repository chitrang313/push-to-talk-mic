"""The small sign over other windows, with a real window."""

import ctypes
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class SignTest(unittest.TestCase):
    def setUp(self):
        import sign
        import window
        from settings import Settings

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.window = window.Window(Settings(Path(folder.name) / "settings.json"), lambda tell: mock.Mock(in_front=False))
        self.addCleanup(self.window.root.destroy)
        self.window.sign = self.sign = sign.Sign(self.window)
        for event, value in (("connection", "USB"), ("status", ("OK", 0.0)), ("activity", "ready")):
            self.window.state.on(event, value)

    def seen(self, activity):
        self.window.state.on("activity", activity)
        self.window._show_sign()
        self.window.root.update()
        return float(self.sign.attributes("-alpha")) > 0

    def test_only_while_you_work_in_another_window(self):
        self.assertEqual([self.seen(a) for a in ("listening", "converting", "typed")], [True, True, False])
        self.window.core.in_front = True
        self.assertFalse(self.seen("listening"))
        self.window.core.in_front = False
        self.window.settings["sign"] = False
        self.assertFalse(self.seen("listening"))

    def test_windows_ends_the_whole_app_and_not_only_the_sign(self):
        with mock.patch.object(self.window.root, "quit") as end:
            ctypes.windll.user32.SendMessageW(ctypes.c_void_p(int(self.sign.frame(), 16)), 0x10, 0, 0)
            self.window.root.update()
        end.assert_called_once()
        self.assertTrue(self.sign.winfo_exists())


if __name__ == "__main__":
    unittest.main()
