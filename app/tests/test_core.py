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

    def hello(self, words=b""):
        pass

    def read(self):
        time.sleep(0.01)
        if self.closed:
            raise Lost("closed")
        return b"@STATUS OK 0.00\n"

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
        self.thread = threading.Thread(target=self.core._connect, daemon=True)
        self.addCleanup(self.finish)

    def finish(self):
        self.core.stop()
        self.thread.join(5)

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

    def test_only_the_cable(self):
        self.core.settings["connect"] = "usb"
        self.thread.start()
        time.sleep(0.6)
        self.assertEqual(self.found_by_air, [])


if __name__ == "__main__":
    unittest.main()
