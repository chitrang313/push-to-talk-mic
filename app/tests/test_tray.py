"""The icon near the clock. It is really there for a moment."""

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TrayTest(unittest.TestCase):
    def test_a_second_start_opens_the_window(self):
        import tray

        tray._NAME = "PushToTalkMicTrayTest"  # not the one of an app that is open now
        told = []
        self.assertFalse(tray.open_running())
        icon = tray.Tray(told.append)
        icon.show(True)
        self.assertTrue(tray.open_running())
        end = time.monotonic() + 3
        while not told and time.monotonic() < end:
            time.sleep(0.01)
        self.assertEqual((told, icon.visible), (["open"], True))
        icon.close()
        self.assertIsNone(icon.window)
        self.assertFalse(tray.open_running())


if __name__ == "__main__":
    unittest.main()
