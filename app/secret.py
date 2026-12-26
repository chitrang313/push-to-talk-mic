"""Keeps your voice private in the air. Only the app and the mic can read what they send each other.

The messages are explained in firmware/push_to_talk/secret.h, which does the same on the mic.
"""

import hashlib
import os
import struct

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

KEY, SEAL, HEAD = 32, 16, 5


class NotGenuine(Exception):
    """The other side could not prove who it is, or a message was changed."""


def keys_from(mixed, hello, reply):
    """Two keys that only the two sides can work out: for app to mic, and for mic to app."""
    salt = hashlib.sha256(hello + reply).digest()
    keys = HKDF(SHA256(), 2 * KEY, salt, b"push-to-talk mic").derive(mixed)
    return AESGCM(keys[:KEY]), AESGCM(keys[KEY:])


def load_key(path):
    """This computer's lasting key. It is made once."""
    try:
        return X25519PrivateKey.from_private_bytes(path.read_bytes())
    except (OSError, ValueError):
        key = X25519PrivateKey.generate()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
            file.write(key.private_bytes_raw())
        return key


class Secret:
    def __init__(self, own):
        self.own, self.fresh = own, X25519PrivateKey.generate()
        self.sent = self.heard = 0
        self.hello = b"\x01" + own.public_key().public_bytes_raw() + self.fresh.public_key().public_bytes_raw()

    def accept(self, answer):
        """Reads the mic's answer. Returns the mic's lasting key, which tells one mic from another."""
        if len(answer) != 1 + 2 * KEY + 1 + SEAL or answer[0] != 2:
            raise NotGenuine("wrong answer")
        reply, proof = answer[: 1 + 2 * KEY], answer[1 + 2 * KEY :]
        lasting, once = (X25519PublicKey.from_public_bytes(reply[i : i + KEY]) for i in (1, 1 + KEY))
        try:
            mixed = self.fresh.exchange(once) + self.own.exchange(once) + self.fresh.exchange(lasting)
            self.to_mic, self.from_mic = keys_from(mixed, self.hello, reply)
            self.from_mic.decrypt(bytes(12), proof, None)
        except (ValueError, InvalidTag):
            raise NotGenuine("no proof") from None
        return reply[1 : 1 + KEY]

    def lock(self, text):
        self.sent += 1
        head = struct.pack("<BI", 3, self.sent)
        return head + self.to_mic.encrypt(head[1:] + bytes(8), text, head)

    def unlock(self, packet):
        head = packet[:HEAD]
        if len(packet) < HEAD + SEAL or head[0] != 3:
            raise NotGenuine("not a message")
        count = struct.unpack("<I", head[1:])[0]
        if count <= self.heard:
            raise NotGenuine("a repeated message")
        try:
            text = self.from_mic.decrypt(head[1:] + bytes(8), packet[HEAD:], head)
        except InvalidTag:
            raise NotGenuine("a changed message") from None
        self.heard = count
        return text
