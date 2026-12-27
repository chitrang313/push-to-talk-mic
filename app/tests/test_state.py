import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from devices import can_restart_bluetooth
from state import State, battery_percent


class StateTest(unittest.TestCase):
    def setUp(self):
        self.time = 100.0
        self.state = State(lambda: self.time)

    def after(self, *events, wait=0):
        for event, value in events:
            self.state.on(event, value)
        self.time += wait
        return self.state.view()

    READY = (("activity", "ready"), ("connection", "USB"), ("status", ("OK", 0.0)))

    def test_first_start(self):
        self.assertEqual(self.after(("activity", "starting")).title, "Looking for your mic")
        self.after(("download", ("medium", 0.43)))
        self.assertEqual(self.state.note(), ("Speech model: 43% of 547 MB.", "Cancel"))
        view = self.after(("connection", "USB"))
        self.assertIn("43%", view.hint)
        self.assertEqual((view.button, view.part), ("Cancel", 0.43))
        self.assertEqual(self.after(("download", None)).title, "Getting ready")
        self.assertEqual(self.after(("status", ("OK", 0.0)), ("activity", "ready")).title, "Ready")
        self.assertEqual(self.state.note(), ("", ""))

    def test_cancelled_download(self):
        self.after(("activity", "starting"), ("download", ("medium", 0.15)), ("no model", ("medium", 0.152)))
        self.assertEqual(self.state.note()[1], "Download")
        view = self.after(("connection", "USB"))
        self.assertEqual((view.title, view.button), ("Speech model missing", "Download"))
        self.assertIn("83 of 547 MB", view.hint)
        self.assertNotIn(" 0 of", self.after(("no model", ("medium", 0.0))).hint)
        self.assertEqual(self.after(("download", ("medium", 0.152))).button, "Cancel")

    def test_another_model(self):
        self.after(*self.READY, ("model", "medium"))
        self.assertEqual(self.after(("download", ("large", 0.5))).title, "Ready")  # you can go on talking
        self.assertEqual(self.after(("download", None), ("activity", "starting")).title, "Getting ready")
        self.after(("model", "large"), ("activity", "ready"))
        self.assertEqual((self.state.view().title, self.state.model), ("Ready", "large"))

    def test_one_recording(self):
        self.after(*self.READY)
        self.assertEqual(self.after(("activity", "listening")).light, "red")
        self.assertEqual(self.after(("activity", "converting"), wait=60).title, "Converting")
        self.assertEqual(self.after(("text", ("hello", 0.93)), ("activity", "typed")).hint, "It took 0.9 seconds.")
        self.assertEqual(self.after(wait=4).title, "Ready")

    def test_problem_goes_away_by_itself(self):
        self.after(*self.READY)
        view = self.after(("problem", ("Allow the app to type", "Open System Settings.")))
        self.assertEqual((view.title, view.light), ("Allow the app to type", "yellow"))
        self.assertEqual(self.after(wait=13).title, "Ready")

    def test_lost_while_talking(self):
        self.after(*self.READY)
        self.assertEqual(self.after(("activity", "listening"), ("connection", "searching")).title, "Looking for your mic")

    def test_every_way_of_not_being_connected_says_what_to_do(self):
        for name in ("searching", "no bluetooth", "bluetooth stuck", "other mic", "usb busy"):
            view = self.after(("activity", "ready"), ("connection", name))
            self.assertTrue(view.title and view.hint, name)
            self.assertIsNone(self.state.battery)
        self.assertEqual(bool(self.after(("connection", "bluetooth stuck")).button), can_restart_bluetooth)

    def test_approve(self):
        self.after(("activity", "ready"), ("connection", "Bluetooth"))
        self.assertEqual(self.after(("activity", "approve")).light, "blue")
        self.assertEqual(self.after(("status", ("OK", 3.9))).title, "Ready")

    def test_microphone_faults(self):
        self.after(*self.READY)
        for name in ("NODATA", "STUCK", "SIDE"):
            self.assertEqual(self.after(("status", (name, 0.0))).light, "yellow")
        self.assertEqual(self.after(("status", ("WAIT", 0.0))).title, "Ready")

    def test_asleep(self):
        self.after(("activity", "ready"), ("connection", "Bluetooth"))
        self.assertEqual(self.after(("asleep", None), ("connection", "searching")).title, "Your mic is asleep")
        self.after(("connection", "Bluetooth"))
        self.assertEqual(self.after(("connection", "searching")).title, "Looking for your mic")

    def test_short_presses(self):
        self.after(("connection", "USB"), ("activity", "ready"))
        self.assertEqual([self.after(("activity", what)).title for what in ("line", "enter", "bullet")],
                         ["New line", "Enter pressed", "Bullet point"])  # fmt: skip

    def test_battery(self):
        self.assertIsNone(battery_percent(0.0))
        self.assertEqual([battery_percent(v) for v in (4.2, 4.15, 3.78, 3.2, 3.0)], [100, 100, 50, 0, 0])
        steps = [battery_percent(3.0 + i / 100) for i in range(125)]
        self.assertEqual(steps, sorted(steps))
        self.after(("connection", "Bluetooth"), ("status", ("OK", 3.78)))
        self.assertEqual(self.state.battery, 50)

    def test_battery_does_not_jump(self):
        self.after(("connection", "Bluetooth"))
        shown = []
        for volts in (3.837, 3.851, 3.83, 3.844, 3.851, 3.81, 3.83, 3.84, 4.05, 0.0, 3.78):
            self.after(("status", ("OK", volts)))
            shown.append(self.state.battery)
        self.assertEqual(shown, [61, 61, 61, 61, 61, 56, 56, 61, 90, None, 50])
        self.after(("connection", "searching"), ("connection", "Bluetooth"))
        self.assertIsNone(self.state.battery)  # it may be a charged one now


if __name__ == "__main__":
    unittest.main()
