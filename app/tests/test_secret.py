import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
import devices
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from link import Link
from secret import NotGenuine, Secret, keys_from, load_key

public = lambda key: key.public_key().public_bytes_raw()


class Mic:
    """What the firmware does, for the tests."""

    def __init__(self):
        self.own = X25519PrivateKey.generate()

    def answer(self, hello):
        lasting, once = (X25519PublicKey.from_public_bytes(hello[i : i + 32]) for i in (1, 33))
        fresh = X25519PrivateKey.generate()
        reply = b"\x02" + public(self.own) + public(fresh)
        mixed = fresh.exchange(once) + fresh.exchange(lasting) + self.own.exchange(once)
        self.from_app, self.to_app = keys_from(mixed, hello, reply)
        self.count = 0
        return reply + self.to_app.encrypt(bytes(12), b"P", None)

    def lock(self, text):
        self.count += 1
        head = b"\x03" + self.count.to_bytes(4, "little")
        return head + self.to_app.encrypt(head[1:] + bytes(8), text, head)

    def unlock(self, packet):
        return self.from_app.decrypt(packet[1:5] + bytes(8), packet[5:], packet[:5])


class SecretTest(unittest.TestCase):
    def setUp(self):
        self.mic, self.app = Mic(), Secret(X25519PrivateKey.generate())
        self.assertEqual(self.app.accept(self.mic.answer(self.app.hello)), public(self.mic.own))

    def test_both_ways(self):
        for text in (b"live\n", b"x" * 474, b"live\n"):
            packet = self.app.lock(text)
            self.assertNotIn(text, packet)
            self.assertEqual(self.mic.unlock(packet), text)
            self.assertEqual(self.app.unlock(self.mic.lock(text)), text)

    def test_changed_message(self):
        packet = self.mic.lock(b"@ENTER\n")
        for i in range(len(packet)):
            changed = bytearray(packet)
            changed[i] ^= 1
            with self.assertRaises(NotGenuine):
                self.app.unlock(bytes(changed))
        self.assertEqual(self.app.unlock(packet), b"@ENTER\n")

    def test_repeated_message(self):
        first, second = self.mic.lock(b"1"), self.mic.lock(b"2")
        self.app.unlock(second)
        for old in (first, second):
            with self.assertRaises(NotGenuine):
                self.app.unlock(old)

    def test_fake_mic_that_copies_the_real_key(self):
        fake, app = Mic(), Secret(X25519PrivateKey.generate())
        answer = bytearray(fake.answer(app.hello))
        answer[1:33] = public(self.mic.own)
        with self.assertRaises(NotGenuine):
            app.accept(bytes(answer))

    def test_old_answer_does_not_work_again(self):
        old = self.mic.answer(self.app.hello)
        with self.assertRaises(NotGenuine):
            Secret(X25519PrivateKey.generate()).accept(old)

    def test_nonsense(self):
        for packet in (b"", b"\x02", bytes(82), b"\x02" + bytes(81)):
            with self.assertRaises(NotGenuine):
                Secret(X25519PrivateKey.generate()).accept(packet)
            with self.assertRaises(NotGenuine):
                self.app.unlock(packet)

    def test_lasting_key_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new" / "app.key"
            self.assertEqual(public(load_key(path)), public(load_key(path)))


class Radio:
    """Stands in for the Bluetooth library."""

    def __init__(self, *mics):
        self.mics = {f"00:0{i}": mic for i, mic in enumerate(mics)}
        self.closed = []
        self.breaks = 0
        radio = self

        class Scanner:
            @staticmethod
            async def find_device_by_filter(wanted, timeout, service_uuids):
                return next((d for d in map(lambda a: SimpleNamespace(address=a), radio.mics) if wanted(d, None)), None)

        class Client:
            def __init__(self, device, disconnected_callback, **_):
                self.address, self.gone = device.address, disconnected_callback
                self.mic, self.first = radio.mics[device.address], True

            async def connect(self):
                if radio.breaks:
                    radio.breaks -= 1
                    raise devices.BleakError("Unreachable")

            async def start_notify(self, _, heard):
                self.heard = heard

            async def write_gatt_char(self, _, data, response):
                if data[0] == 1:
                    packet = self.mic.answer(data)
                else:
                    self.mic.said = self.mic.unlock(data)
                    packet = self.mic.lock(b"@STATUS OK 3.91\n")
                asyncio.get_running_loop().call_soon(self.heard, None, bytearray(packet))

            async def disconnect(self):
                radio.closed.append(self.address)
                self.gone(self)

        self.patch = mock.patch.multiple(devices, BleakScanner=Scanner, BleakClient=Client)


class BluetoothTest(unittest.TestCase):
    def connect(self, radio, **options):
        with radio.patch:
            return devices.BluetoothDevice(self.own, **options)

    def setUp(self):
        self.own = X25519PrivateKey.generate()

    def test_connects_and_hears(self):
        mic = Mic()
        device = self.connect(Radio(mic))
        self.assertEqual(Link().feed(device.read()), [("status", ("OK", 3.91))])
        self.assertEqual((mic.said, device.key), (b"live\nstatus\n", public(mic.own)))
        device.close()
        self.assertEqual(mic.said, b"bye\n")
        with self.assertRaises(devices.Lost):
            device.read()

    def test_second_try_after_a_quick_failure(self):
        radio = Radio(Mic())
        radio.breaks = 1 if sys.platform == "win32" else 0
        self.connect(radio).close()

    def test_no_answer(self):
        radio = Radio(Mic())
        radio.breaks = 9
        with self.assertRaises(devices.NoAnswer):
            self.connect(radio)

    def test_only_your_own_mic(self):
        yours, other = Mic(), Mic()
        radio = Radio(other, yours)
        with self.assertRaises(devices.OtherMic) as error:
            self.connect(radio, known=public(yours.own))
        self.assertEqual(radio.closed, ["00:00"])
        device = self.connect(radio, known=public(yours.own), skip=[str(error.exception)])
        self.assertEqual(device.name, "00:01")

    def test_nothing_there(self):
        with self.assertRaises(devices.Lost):
            self.connect(Radio())


if __name__ == "__main__":
    unittest.main()
