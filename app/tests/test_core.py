"""Finding the mic, with pretended devices."""

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
import core
from devices import Lost, NoAnswer, NoBluetooth
from settings import Settings


class Pretended:
    """A mic that says OK, until it is closed or unplugged."""

    key = b"\1" * 32

    def __init__(self, kind):
        self.kind = self.name = kind
        self.closed = False
        self.message = b"@STATUS OK 0.00\n"

    def hello(self, words=b""):
        pass

    def read(self):
        time.sleep(0.01)
        if self.closed:
            raise Lost("closed")
        return self.message

    def close(self):
        self.closed = True


class Finding(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.told, self.ports, self.usb = [], [], []
        self.air = lambda: Pretended("Bluetooth")
        self.found_by_air = []
        for name, fake in {
            "usb_ports": lambda: list(self.ports),
            "UsbDevice": self.plug_in,
            "BluetoothDevice": self.connect,
        }.items():
            patch = mock.patch.object(core, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        self.core = core.Core(Settings(Path(folder.name) / "settings.json"), lambda e, v: self.told.append((e, v)))
        self.thread = self.core.threads[1]
        self.addCleanup(self.finish)

    def finish(self):
        self.core.stop()
        self.assertFalse(self.thread.is_alive())

    def plug_in(self, port, key):
        self.usb.append(Pretended("USB"))
        return self.usb[-1]

    def connect(self, *_):
        self.found_by_air.append(self.air())
        return self.found_by_air[-1]

    def seconds_until(self, connection, limit=5):
        start = time.monotonic()
        while time.monotonic() - start < limit:
            if ("connection", connection) in self.told:
                return time.monotonic() - start
            time.sleep(0.01)
        self.fail(f"never {connection}: {[v for e, v in self.told if e == 'connection'][-5:]}")

    def test_bluetooth(self):
        self.thread.start()
        self.assertLess(self.seconds_until("Bluetooth"), 0.5)
        self.assertEqual(self.core.settings["mic"], Pretended.key.hex())

    def test_cable_is_seen_while_bluetooth_is_stuck(self):
        go_on = threading.Event()
        self.addCleanup(go_on.set)

        def slow():
            go_on.wait(10)
            return Pretended("Bluetooth")

        self.air = slow
        self.thread.start()
        self.seconds_until("searching")
        self.ports.append("COM9")
        self.assertLess(self.seconds_until("USB"), 1)
        go_on.set()  # Bluetooth is late: it must let go of the mic
        time.sleep(0.3)
        self.assertTrue(self.found_by_air[0].closed)
        self.assertFalse(self.usb[0].closed)

    def test_back_to_bluetooth_when_the_cable_is_unplugged(self):
        self.ports.append("COM9")
        self.thread.start()
        self.seconds_until("USB")
        self.ports.clear()
        self.usb[0].close()
        self.assertLess(self.seconds_until("Bluetooth"), 1)

    def test_the_mic_falls_asleep_and_wakes_up(self):
        self.thread.start()
        self.seconds_until("Bluetooth")
        self.told.clear()
        self.air = lambda: time.sleep(0.7) or Pretended("Bluetooth")  # then you press its button
        self.found_by_air[0].message = b"@SLEEP\n"
        self.assertLess(self.seconds_until("Bluetooth"), 2)
        news = [e for e in self.told if e[0] in ("asleep", "connection")]
        self.assertEqual(news, [("asleep", None), ("connection", "searching"), ("connection", "Bluetooth")])
        self.assertTrue(self.found_by_air[0].closed)

    def test_no_bluetooth(self):
        def missing():
            raise NoBluetooth("off")

        self.air = missing
        self.thread.start()
        self.seconds_until("no bluetooth")
        time.sleep(1)
        after = self.told[self.told.index(("connection", "no bluetooth")) :]
        self.assertNotIn(("connection", "searching"), after)  # the text must not flicker

    def test_stuck_then_restarted(self):
        def stuck():
            raise NoAnswer("Unreachable")

        restarted = threading.Event()

        def restart():
            self.air = lambda: Pretended("Bluetooth")
            restarted.set()

        self.air = stuck
        self.thread.start()
        self.seconds_until("bluetooth stuck")
        self.assertFalse(restarted.is_set(), "only the user may restart Bluetooth")
        with mock.patch.object(core.devices, "restart_bluetooth", restart):
            self.core.restart_bluetooth()
            self.seconds_until("restarting", 0.1)
            self.assertLess(self.seconds_until("Bluetooth"), 1.5)

    def test_a_mic_that_is_only_off_is_not_a_bluetooth_fault(self):
        def stuck():
            raise NoAnswer("Unreachable")

        def nothing():
            raise Lost("no mic found")

        self.air = stuck
        self.thread.start()
        self.seconds_until("bluetooth stuck")
        self.air = nothing
        time.sleep(1.5)
        self.assertEqual(self.told[-1], ("connection", "searching"))

    def test_the_mic_is_remembered_only_after_it_allowed_this_app(self):
        mic = Pretended("Bluetooth")
        mic.message = b"@APPROVE\n"
        self.air = lambda: mic
        self.thread.start()
        self.seconds_until("Bluetooth")
        self.assertEqual(self.core.settings["mic"], "")
        mic.message = b"@STATUS OK 0.00\n"
        time.sleep(0.3)
        self.assertEqual(self.core.settings["mic"], Pretended.key.hex())

    def test_new_setting_lets_go_of_the_mic(self):
        self.thread.start()
        self.seconds_until("Bluetooth")
        self.ports.append("COM9")
        self.core.settings["connect"] = "usb"
        self.core.reconnect()
        self.assertLess(self.seconds_until("USB"), 1)
        self.assertTrue(self.found_by_air[0].closed)

    def test_unexpected_errors_do_not_end_it(self):
        def broken():
            self.air = lambda: Pretended("Bluetooth")
            raise RuntimeError("something new")

        self.air = broken
        with self.assertLogs("core", "ERROR"):
            self.thread.start()
            self.seconds_until("Bluetooth")

    def test_closing_frees_the_mic(self):
        self.ports.append("COM9")
        self.thread.start()
        self.seconds_until("USB")
        start = time.monotonic()
        self.core.stop()
        self.assertTrue(self.usb[0].closed)
        self.assertLess(time.monotonic() - start, 0.5)

    def test_only_the_cable(self):
        self.core.settings["connect"] = "usb"
        self.thread.start()
        time.sleep(0.6)
        self.assertEqual(self.found_by_air, [])


class PretendedWhisper:
    def __init__(self, name):
        self.name, self.running, self.go_on = name, False, threading.Event()

    def start(self):
        self.running = True

    def text(self, sound, language, *more):
        self.asked = (language, *more)
        self.go_on.wait(5)
        if not self.running:
            raise core.Problem("stopped", "")
        return "hello"

    def stop(self):
        self.running = False
        self.go_on.set()


class PretendedModel:
    """Its download goes on until finish is set."""

    def __init__(self, name, here):
        self.name, self.here = name, here
        self.translates = name == "Small"  # here only, to test it
        self.finish = threading.Event()
        self.downloads = 0

    def find(self):
        return self.name if self.here else None

    def reuse(self):
        return None

    def part(self):
        return 0.5

    def download(self, progress, go_on):
        self.downloads += 1
        while go_on():
            progress(0.6)
            time.sleep(0.01)
            if self.finish.is_set():
                self.here = True
                return self.name
        return None


class Speech(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.told = []
        self.whispers = {}  # by model: the first one uses the graphics card
        self.models = {"small": PretendedModel("Small", False), "medium": PretendedModel("Medium", True)}
        for where, name, fake in (
            (core, "MODELS", self.models),
            (core.speech, "engines", lambda model: iter(self.whispers[model])),
            (core, "RETRY_SECONDS", 0.05),
        ):
            patch = mock.patch.object(where, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        for m in self.models.values():
            self.whispers[m.name] = [PretendedWhisper(m.name + " with graphics card"), PretendedWhisper(m.name + " without")]
        self.make(folder.name)

    def make(self, folder, **settings):
        self.settings = Settings(Path(folder) / "settings.json")
        for name, value in settings.items():
            self.settings[name] = value
        self.core = core.Core(self.settings, lambda e, v: self.told.append((e, v)))

    def start(self, go_on=True):
        if go_on:
            for pair in self.whispers.values():
                pair[0].go_on.set()
        self.core.threads[0].start()
        self.core.threads[2].start()
        self.addCleanup(self.finish)

    def finish(self):
        self.core.stop()
        for i in (0, 2):
            self.core.threads[i].join(2)
            self.assertFalse(self.core.threads[i].is_alive())
        self.assertFalse(any(w.running for pair in self.whispers.values() for w in pair))

    def wait_for(self, event, value, after=0):
        end = time.monotonic() + 3
        while (event, value) not in self.told[after:]:
            self.assertLess(time.monotonic(), end, f"never {event} {value}: {self.told[-5:]}")
            time.sleep(0.01)

    def test_closing_while_it_loads_leaves_nothing_behind(self):
        self.start(go_on=False)
        time.sleep(0.1)
        self.assertTrue(self.whispers["Medium"][0].running)

    def test_cancel_and_download_later(self):
        medium = self.models["medium"]
        medium.here = False
        self.start()
        self.wait_for("download", ("medium", 0.6))
        self.core.cancel_download()
        time.sleep(0.1)
        self.assertEqual(self.told[-1], ("no model", ("medium", 0.5)))
        self.assertFalse(Settings(self.settings.path)["download"])  # it stays cancelled when the app opens again
        self.assertEqual(medium.downloads, 1)
        self.core._heard("sound", b"")
        self.assertEqual(self.told[-1][0], "problem")
        self.assertTrue(self.core.jobs.empty())  # or it would be typed much later, somewhere else
        medium.finish.set()
        self.core.download()
        self.wait_for("activity", "ready")
        self.assertTrue(Settings(self.settings.path)["download"])

    def test_stays_cancelled_when_the_app_opens_again(self):
        self.models["medium"].here = False
        self.make(self.settings.path.parent, download=False)
        self.start()
        self.wait_for("no model", ("medium", 0.5))
        self.assertEqual(self.models["medium"].downloads, 0)

    def test_the_old_model_works_until_the_new_one_is_here(self):
        self.start()
        self.wait_for("model", "medium")
        self.core.choose_model("small")
        self.wait_for("download", ("small", 0.6))
        self.assertTrue(self.core.ready and self.whispers["Medium"][0].running)
        self.models["small"].finish.set()
        self.wait_for("model", "small")
        self.assertEqual((self.whispers["Medium"][0].running, self.whispers["Small"][0].running), (False, True))
        self.assertEqual(Settings(self.settings.path)["model"], "small")

    def test_cancel_keeps_the_old_model(self):
        self.start()
        self.wait_for("model", "medium")
        self.core.choose_model("small")
        self.wait_for("download", ("small", 0.6))
        self.core.cancel_download()
        time.sleep(0.1)
        self.assertEqual(self.told[-1], ("download", None))
        self.assertEqual((self.settings["model"], self.settings["download"]), ("medium", True))
        self.assertTrue(self.core.ready and self.whispers["Medium"][0].running)

    def test_goes_back_if_the_new_model_does_not_work(self):
        self.models["small"].here = True
        self.whispers["Small"] = [mock.Mock(running=False, start=mock.Mock(side_effect=OSError("too big")))]
        self.start()
        self.wait_for("model", "medium")
        before = len(self.told)
        with self.assertLogs("core", "ERROR"):
            self.core.choose_model("small")
            self.wait_for("model", "medium", before)
        self.assertEqual([v[0] for e, v in self.told if e == "problem"], ["Small does not work on this computer"])
        self.assertEqual(self.settings["model"], "medium")
        self.assertTrue(self.whispers["Medium"][0].running)

    def say(self, **settings):
        """Says something, and gives what was typed and pressed."""
        for name, value in settings.items():
            self.settings[name] = value
        keys = []
        with mock.patch.object(core, "type_text", keys.append), \
             mock.patch.object(core, "press_enter", lambda: keys.append("ENTER")), \
             mock.patch.object(core.speech, "has_speech", lambda sound: True):  # fmt: skip
            before = len(self.told)
            self.core._heard("sound", b"sound")
            self.wait_for("activity", "typed", before)
        return keys

    def test_enter_after_every_text(self):
        self.start()
        self.wait_for("activity", "ready")
        self.assertEqual(self.say(), ["hello "])
        self.assertEqual(self.say(enter=True), ["hello", "ENTER"])

    def test_short_presses_and_spoken_lines(self):
        self.start()
        self.wait_for("activity", "ready")
        typed = []
        with mock.patch.object(core, "type_text", typed.append), mock.patch.object(core, "press_enter", lambda: typed.append("ENTER")):
            for press in ("bullet", "bullet", "line", "bullet", "enter", "bullet"):  # a new line only if it is needed
                before = len(self.told)
                self.core._heard(press, None)
                self.wait_for("activity", press, before)
        self.assertEqual(typed, ["• ", "\n• ", "\n", "• ", "ENTER", "• "])
        for text, spoken, expected in (("Milk, new line, eggs.", True, "Milk\nEggs. "), ("New line.", True, "\n"),
                                       ("Bullet point tea", True, "• Tea "), ("Milk, new line, eggs.", False, "Milk, new line, eggs. ")):  # fmt: skip
            with mock.patch.object(core.speech, "speech_only", lambda _, text=text: text):
                self.assertEqual(self.say(spoken=spoken), [expected])

    def test_words_and_english_reach_whisper(self):
        self.models["small"].here = True
        self.start()
        self.wait_for("activity", "ready")
        self.say(words="Ahmedabad", write="english")
        self.assertEqual(self.whispers["Medium"][0].asked, ("auto", "Ahmedabad", False))  # it cannot translate
        self.core.choose_model("small")
        self.wait_for("model", "small")
        self.say()
        self.assertEqual(self.whispers["Small"][0].asked, ("auto", "Ahmedabad", True))

    def test_unexpected_errors_are_tried_again(self):
        find = mock.Mock(side_effect=[PermissionError("a virus scanner holds the file"), "Medium", "Medium"])
        with mock.patch.object(self.models["medium"], "find", find), self.assertLogs("core", "ERROR"):
            self.start()
            self.wait_for("activity", "ready")

    def test_an_unknown_model_in_the_settings(self):
        self.make(self.settings.path.parent, model="gigantic")
        self.assertEqual(self.settings["model"], "medium")


if __name__ == "__main__":
    unittest.main()
