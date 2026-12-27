"""Finds the mic, by USB cable or Bluetooth. Both give the same simple device: read, write, close."""

import asyncio
import logging
import queue
import sys
import threading
import time

import serial
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakBluetoothNotAvailableError, BleakError
from serial.tools import list_ports

from secret import NotGenuine, Secret

log = logging.getLogger(__name__)

SERVICE = "7a1c0001-52f4-4e0b-9c1d-5a7b3e9f2c10"
TO_PC = "7a1c0002-52f4-4e0b-9c1d-5a7b3e9f2c10"
FROM_PC = "7a1c0003-52f4-4e0b-9c1d-5a7b3e9f2c10"
HELLO = b"live\n"  # the mic sends to an app that says this every 2 seconds
FIRST_HELLO = HELLO + b"status\n"
GOODBYE = b"bye\n"  # the mic is free for the next app at once

SEARCH_SECONDS = 3
CONNECT_SECONDS = 12  # longer than Windows itself needs to give up. Stopping it halfway can hang older adapters
ESPRESSIF, WCH = 0x303A, 0x1A86  # the makers of the board's two USB sockets


class Lost(Exception):
    """The mic is gone: unplugged, switched off or out of reach."""


class NoAnswer(Lost):
    """The mic is there, but Bluetooth could not connect to it."""


class OtherMic(Lost):
    """Somebody else's mic, or a new board."""


class Busy(Exception):
    """Another program uses the USB port."""


class NoBluetooth(Exception):
    """This computer has no Bluetooth, or it is switched off."""


class UsbDevice:
    kind = "USB"

    def __init__(self, port, own_key):
        self.name = port
        self.port = serial.Serial(baudrate=921600, timeout=0.05, write_timeout=1)
        self.port.dtr = self.port.rts = False  # they can restart the board
        self.port.port = port
        try:
            self.port.open()
        except serial.SerialException as error:
            raise (Busy if "PermissionError" in str(error) or "busy" in str(error) else Lost)(str(error)) from None
        self.hello(FIRST_HELLO + b"key %s\n" % own_key.public_key().public_bytes_raw().hex().encode())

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
        try:
            self.port.write(GOODBYE)
        except (serial.SerialException, OSError):
            pass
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

    def __init__(self, own_key, known=None, skip=()):
        """Connects to the first mic that shows up, except those with an address in skip.

        known is the lasting key of your mic, once it has one.
        """
        self.received = queue.SimpleQueue()
        self.client = None
        device = _background.run(self._search(skip), SEARCH_SECONDS + 5)
        if not device:
            raise Lost("no mic found")
        self.name = device.address
        try:
            _background.run(self._open(device, own_key), 2 * CONNECT_SECONDS + 10)
        except Lost as error:
            raise NoAnswer(str(error)) from None
        if known and self.key != known:
            self.close()
            raise OtherMic(self.name)
        self.hello(FIRST_HELLO)

    @staticmethod
    async def _search(skip):
        """Ends as soon as a mic is seen."""
        return await BleakScanner.find_device_by_filter(
            lambda device, _: device.address not in skip, timeout=SEARCH_SECONDS, service_uuids=[SERVICE]
        )

    async def _open(self, device, own_key):
        # Windows remembers what a mic offers, which saves time. If that is out of date, ask the mic.
        for remembered in (True, False) if sys.platform == "win32" else (False,):
            self.client = BleakClient(
                device,
                disconnected_callback=self._gone,
                timeout=CONNECT_SECONDS,
                winrt={"use_cached_services": remembered},
            )
            answer, start = asyncio.get_running_loop().create_future(), time.monotonic()
            try:
                await self.client.connect()
                await self.client.start_notify(TO_PC, lambda _, data: self._arrived(bytes(data), answer))
                self.secret = Secret(own_key)
                await self.client.write_gatt_char(FROM_PC, self.secret.hello, response=True)
                self.key = self.secret.accept(await asyncio.wait_for(answer, 4))
                return
            except (BleakError, OSError, NotGenuine) as error:
                log.info("Bluetooth, %s: %r", "remembered" if remembered else "fresh", error)
                await self._drop()
                if not remembered or time.monotonic() - start > 3:  # slow means that the radio is the problem
                    raise BleakError(str(error)) from None

    def _gone(self, client):
        if client is self.client:
            self.received.put(None)

    def _arrived(self, packet, answer):
        if not answer.done():
            answer.set_result(packet)
            return
        try:
            self.received.put(self.secret.unlock(packet))
        except NotGenuine as error:
            log.warning("ignored %s", error)

    async def _drop(self):
        client, self.client = self.client, None
        try:
            if client:
                await client.disconnect()
        except (BleakError, OSError, TypeError):  # bleak gives a TypeError if it never got connected
            pass

    def read(self):
        """What arrived, or nothing after a short wait."""
        if not self.client:
            raise Lost("closed")
        try:
            data = self.received.get(timeout=0.05)
        except queue.Empty:
            return b""
        if data is None:
            raise Lost("disconnected")
        return data

    def hello(self, words=HELLO):
        client = self.client
        if not client:
            raise Lost("closed")
        _background.run(client.write_gatt_char(FROM_PC, self.secret.lock(words), response=False), 5)

    def close(self):
        try:
            self.hello(GOODBYE)
        except Lost:
            pass
        try:
            _background.run(self._drop(), 5)
        except Lost:
            pass
