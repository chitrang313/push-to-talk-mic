"""Which keys are pressed. Nothing is really typed here."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
import keyboard


class KeyboardTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows(self):
        sent = []
        with mock.patch.object(keyboard, "_send", sent.extend):
            keyboard.type_text("a\n\u2022 क")
            keyboard.press_enter()
        up, letter = 2, 4
        typed = [(0, ord(c), letter | end) for c in "\u2022 क" for end in (0, up)]
        shift_enter = [(0x10, 0, 0), (0x0D, 0, 0), (0x0D, 0, up), (0x10, 0, up)]
        self.assertEqual(sent, [(0, 97, letter), (0, 97, letter | up), *shift_enter, *typed, (0x0D, 0, 0), (0x0D, 0, up)])

    @unittest.skipUnless(sys.platform == "darwin", "Mac only")
    def test_mac(self):
        pressed = []
        with mock.patch.object(keyboard, "_press", lambda key, units=None, held=0: pressed.append((key, units and units.tolist(), held))):
            keyboard.type_text("a\nb")
            keyboard.press_enter()
        self.assertEqual(pressed, [(0, [97], 0), (36, None, 0x20000), (0, [98], 0), (36, None, 0)])


if __name__ == "__main__":
    unittest.main()
