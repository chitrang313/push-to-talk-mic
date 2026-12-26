"""Finds the mic, by USB cable or Bluetooth. Both give the same simple device: read, write, close."""

import asyncio
import logging
import queue
import sys
import threading

import serial
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakBluetoothNotAvailableError, BleakError
from serial.tools import list_ports

log = logging.getLogger(__name__)

SERVICE = "7a1c0001-52f4-4e0b-9c1d-5a7b3e9f2c10"
TO_PC = "7a1c0002-52f4-4e0b-9c1d-5a7b3e9f2c10"
FROM_PC = "7a1c0003-52f4-4e0b-9c1d-5a7b3e9f2c10"
HELLO = b"live\n"  # the mic sends to an app that says this every 2 seconds
FIRST_HELLO = HELLO + b"status\n"

SEARCH_SECONDS = 3
CONNECT_SECONDS = 6
ESPRESSIF, WCH = 0x303A, 0x1A86  # the makers of the board's two USB sockets


class Lost(Exception):
    """The mic is gone: unplugged, switched off or out of reach."""


class NoAnswer(Lost):
    """The mic is there, but Bluetooth could not connect to it."""


class Busy(Exception):
    """Another program uses the USB port."""


class NoBluetooth(Exception):
    """This computer has no Bluetooth, or it is switched off."""


class UsbDevice:
    kind = "USB"

    def __init__(self, port):
        self.name = port
        self.port = serial.Serial(baudrate=921600, timeout=0.05, write_timeout=1)
        self.port.dtr = self.port.rts = False  # they can restart the board
        self.port.port = port
        try:
            self.port.open()
        except serial.SerialException as error:
            raise (Busy if "PermissionError" in str(error) or "busy" in str(error) else Lost)(str(error)) from None
        self.hello(FIRST_HELLO)

    def read(self):
        """What arrived, or nothing after a short wait."""
        try:
            return self.port.read(self.port.in_waiting or 1)
        except (serial.SerialException, OSError, TypeError) as error:
            raise Lost(str(error)) from None

    def hello(self, words=HELLO):
        try:
            self.port.write(words)
        except (serial.SerialException, OSError) as error:
            raise Lost(str(error)) from None

    def close(self):
        self.port.close()


def usb_ports():
    """Every port that may be the mic. Other ESP32 boards look the same until you talk to them."""
    ports = [p for p in list_ports.comports() if p.vid == ESPRESSIF or (p.vid == WCH and (p.pid or 0) >> 4 == 0x55D)]
    return [p.device for p in sorted(ports, key=lambda p: p.vid != ESPRESSIF)]


class _Background:
    """Bluetooth needs an event loop. This keeps one running in its own thread."""

    def __init__(self):
        self.loop = None

    def run(self, work, timeout):
        if not self.loop:
            self.loop = asyncio.new_event_loop()
            threading.Thread(target=self.loop.run_forever, name="bluetooth", daemon=True).start()
        job = asyncio.run_coroutine_threadsafe(work, self.loop)
        try:
            return job.result(timeout)
        except TimeoutError:
            job.cancel()
            raise Lost("Bluetooth did not answer") from None
        except BleakBluetoothNotAvailableError as error:
            raise NoBluetooth(error.reason.name) from None
        except (BleakError, OSError) as error:
            raise Lost(str(error)) from None


_background = _Background()
can_restart_bluetooth = sys.platform == "win32"


def restart_bluetooth():
    """Switches this computer's Bluetooth off and on. Some older adapters need that when they hang."""

    async def restart():
        from winrt.windows.devices.radios import Radio, RadioKind, RadioState

        await Radio.request_access_async()
        for radio in await Radio.get_radios_async():
            if radio.kind == RadioKind.BLUETOOTH:
                await radio.set_state_async(RadioState.OFF)
                await asyncio.sleep(2)
                await radio.set_state_async(RadioState.ON)
                await asyncio.sleep(2)

    _background.run(restart(), 20)


class BluetoothDevice:
    kind = "Bluetooth"

    def __init__(self, known=None):
        """Connects to the mic with this address, or without one to the nearest new mic."""
        self.received = queue.SimpleQueue()
        self.client = None
        device = _background.run(self._search(known), SEARCH_SECONDS + 5)
        if not device:
            raise Lost("no mic found")
        try:
            _background.run(self._open(device), 45)
        except Lost as error:
            raise NoAnswer(str(error)) from None
        self.name = device.address

    @staticmethod
    async def _search(known):
        """Ends as soon as the mic is seen."""
        return await BleakScanner.find_device_by_filter(
            lambda device, _: known in (None, device.address), timeout=SEARCH_SECONDS, service_uuids=[SERVICE]
        )

    async def _open(self, device):
        # Quickest first. "remembered" uses what Windows already knows about the mic, "fresh" asks the mic
        # and pairs, and "again" also forgets the old pairing, for a mic that has forgotten this computer.
        for way in ("remembered", "fresh", "again"):
            self.client = BleakClient(
                device,
                disconnected_callback=lambda _: self.received.put(None),
                timeout=CONNECT_SECONDS,
                winrt={"use_cached_services": way == "remembered"},
            )
            try:
                await self.client.connect()
                if sys.platform == "win32" and way != "remembered":  # a Mac pairs by itself at the first write
                    if way == "again":
                        await self.client.unpair()
                    await self.client.pair()
                await self.client.start_notify(TO_PC, lambda _, data: self.received.put(bytes(data)))
                await self.client.write_gatt_char(FROM_PC, FIRST_HELLO, response=True)
                return
            except (BleakError, OSError) as error:
                log.info("Bluetooth, %s: %r", way, error)
                await self._drop()
                if way == "again":
                    raise
                while not self.received.empty():
                    self.received.get()

    async def _drop(self):
        client, self.client = self.client, None
        try:
            if client:
                await client.disconnect()
        except (BleakError, OSError, TypeError):  # bleak gives a TypeError if it never got connected
            pass

    def read(self):
        """What arrived, or nothing after a short wait."""
        try:
            data = self.received.get(timeout=0.05)
        except queue.Empty:
            return b""
        if data is None:
            raise Lost("disconnected")
        return data

    def hello(self):
        client = self.client
        if not client:
            raise Lost("closed")
        _background.run(client.write_gatt_char(FROM_PC, HELLO, response=False), 5)

    def close(self):
        try:
            _background.run(self._drop(), 5)
        except Lost:
            pass
