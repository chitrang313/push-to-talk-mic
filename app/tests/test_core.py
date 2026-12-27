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

    def text(self, sound, language):
        self.go_on.wait(5)
        if not self.running:
            raise core.Problem("stopped", "")
        return "hello"

    def stop(self):
        self.running = False
        self.go_on.set()


class Speech(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.told = []
        self.core = core.Core(Settings(Path(folder.name) / "settings.json"), lambda e, v: self.told.append((e, v)))
        self.whispers = [PretendedWhisper("with graphics card"), PretendedWhisper("without")]
        for where, name, fake in (
            (core.speech, "find_model", lambda: "model"),
            (core.speech, "engines", lambda model: iter(self.whispers)),
            (core, "RETRY_SECONDS", 0.05),
        ):
            patch = mock.patch.object(where, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def test_closing_while_it_loads_leaves_nothing_behind(self):
        self.core.threads[0].start()
        time.sleep(0.1)
        self.assertTrue(self.whispers[0].running)
        self.core.stop()
        self.core.threads[0].join(2)
        self.assertEqual([w.running for w in self.whispers], [False, False])

    def test_cancel_and_download_later(self):
        self.whispers[0].go_on.set()
        tries, finish = [], threading.Event()

        def download_model(progress, go_on):
            tries.append(1)
            while go_on():
                progress(0.5)
                time.sleep(0.01)
                if finish.is_set():
                    return "model"
            return None

        def wait_for(event, value):
            end = time.monotonic() + 3
            while (event, value) not in self.told:
                self.assertLess(time.monotonic(), end, f"never {event} {value}: {self.told[-5:]}")
                time.sleep(0.01)

        for name, fake in (("find_model", lambda: None), ("reuse_model", lambda: None), ("part_here", lambda: 0.5),
                           ("download_model", download_model)):  # fmt: skip
            patch = mock.patch.object(core.speech, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        self.core.threads[0].start()
        wait_for("download", 0.5)
        self.core.cancel_download()
        time.sleep(0.1)
        self.assertEqual(self.told[-1], ("no model", 0.5))
        self.assertFalse(Settings(self.core.settings.path)["download"])  # it stays cancelled when the app opens again
        time.sleep(0.1)
        self.assertEqual(len(tries), 1)
        self.core._heard("sound", b"")
        self.assertEqual(self.told[-1][0], "problem")
        self.assertTrue(self.core.jobs.empty())  # or it would be typed much later, somewhere else
        finish.set()
        self.core.download()
        wait_for("activity", "ready")
        self.assertTrue(Settings(self.core.settings.path)["download"])
        self.core.stop()

    def test_closing_while_the_download_is_cancelled(self):
        self.core.settings["download"] = False
        self.core = core.Core(self.core.settings, lambda e, v: self.told.append((e, v)))
        with mock.patch.object(core.speech, "find_model", lambda: None), \
             mock.patch.object(core.speech, "reuse_model", lambda: None):  # fmt: skip
            self.core.threads[0].start()
            time.sleep(0.1)
            self.assertEqual(self.told[-1][0], "no model")
            self.core.stop()
            self.core.threads[0].join(2)
        self.assertFalse(self.core.threads[0].is_alive())

    def test_unexpected_errors_are_tried_again(self):
        self.whispers[0].go_on.set()
        times = []

        def find_model():
            times.append(1)
            if len(times) == 1:
                raise PermissionError("a virus scanner holds the file")
            return "model"

        with mock.patch.object(core.speech, "find_model", find_model), self.assertLogs("core", "ERROR"):
            self.core.threads[0].start()
            time.sleep(0.4)
        self.assertIn(("activity", "ready"), self.told)
        self.core.stop()


if __name__ == "__main__":
    unittest.main()
