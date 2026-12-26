"""Finds the mic, by USB cable or Bluetooth. Both give the same simple device: read, write, close."""

import asyncio
import logging
import queue
import sys
import threading

import serial
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakError
from serial.tools import list_ports

log = logging.getLogger(__name__)

SERVICE = "7a1c0001-52f4-4e0b-9c1d-5a7b3e9f2c10"
TO_PC = "7a1c0002-52f4-4e0b-9c1d-5a7b3e9f2c10"
FROM_PC = "7a1c0003-52f4-4e0b-9c1d-5a7b3e9f2c10"
HELLO = b"live\n"  # the mic sends to an app that says this every 2 seconds

ESPRESSIF, WCH = 0x303A, 0x1A86  # the makers of the board's two USB sockets


class Lost(Exception):
    """The mic is gone: unplugged, switched off or out of reach."""


class Busy(Exception):
    """Another program uses the USB port."""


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

    def read(self):
        """What arrived, or nothing after a short wait."""
        try:
            return self.port.read(self.port.in_waiting or 1)
        except (serial.SerialException, OSError, TypeError) as error:
            raise Lost(str(error)) from None

    def hello(self):
        try:
            self.port.write(HELLO)
        except (serial.SerialException, OSError) as error:
            raise Lost(str(error)) from None

    def close(self):
        self.port.close()


def find_usb():
    """The port of a plugged-in mic, or None."""
    ports = [p for p in list_ports.comports() if p.vid == ESPRESSIF or (p.vid == WCH and (p.pid or 0) >> 4 == 0x55D)]
    ports.sort(key=lambda p: p.vid != ESPRESSIF)
    return ports[0].device if ports else None


class _Background:
    """Bluetooth needs an event loop. This keeps one running in its own thread."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, name="bluetooth", daemon=True).start()

    def run(self, work, timeout):
        job = asyncio.run_coroutine_threadsafe(work, self.loop)
        try:
            return job.result(timeout)
        except TimeoutError:
            job.cancel()
            raise Lost("Bluetooth did not answer") from None
        except (BleakError, OSError) as error:
            raise Lost(str(error)) from None


_background = None


class BluetoothDevice:
    kind = "Bluetooth"

    def __init__(self, known=None):
        """Connects to the mic with this address, or without one to the nearest new mic."""
        global _background
        _background = _background or _Background()
        self.received = queue.SimpleQueue()
        self.client = None
        _background.run(self._open(known), 45)
        self.name = self.client.address

    async def _open(self, known):
        found = await BleakScanner.discover(timeout=4, service_uuids=[SERVICE], return_adv=True)
        mics = [(adv.rssi, device) for device, adv in found.values() if known in (None, device.address)]
        if not mics:
            raise BleakError("no mic found")
        device = max(mics, key=lambda mic: mic[0])[1]
        for attempt in (1, 2):
            self.client = BleakClient(device, disconnected_callback=lambda _: self.received.put(None), timeout=15)
            try:
                await self.client.connect()
                if sys.platform == "win32":  # a Mac pairs by itself at the first write
                    await self.client.pair()
                await self.client.start_notify(TO_PC, lambda _, data: self.received.put(bytes(data)))
                await self.client.write_gatt_char(FROM_PC, HELLO, response=True)
                return
            except (BleakError, OSError) as error:
                log.info("Bluetooth attempt %d: %s", attempt, error)
                if attempt == 2:
                    await self._drop()
                    raise
                if sys.platform == "win32":  # the board may have forgotten this PC: pair again
                    await self.client.unpair()
                await self._drop()
                while not self.received.empty():
                    self.received.get()

    async def _drop(self):
        try:
            await self.client.disconnect()
        except (BleakError, OSError):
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
        _background.run(self.client.write_gatt_char(FROM_PC, HELLO, response=False), 5)

    def close(self):
        try:
            _background.run(self._drop(), 5)
        except Lost:
            pass
