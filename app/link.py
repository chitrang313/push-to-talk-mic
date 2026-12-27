"""Understands what the mic sends. The same messages come by USB and by Bluetooth."""

import re
import zlib
from array import array

RATE = 16000  # sound samples per second, 16 bits each

_SIGNAL = re.compile(r"@(START SQUEEZED|START|ENTER|LINE|BULLET|SLEEP|APPROVE|MIC ([0-9a-f]{64})|STATUS (\w+) ([\d.]+)|([SQ]) (\d+)|END (\d+) ([0-9A-F]{8}))$")
_MOVE = (-1, -1, -1, -1, 2, 4, 6, 8) * 2
_STEP = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107,
    118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894,
    6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794,
    32767,
)  # fmt: skip


def _change(step, code):
    size = (step >> 3) + (step if code & 4 else 0) + (step >> 1 if code & 2 else 0) + (step >> 2 if code & 1 else 0)
    return -size if code & 8 else size


# Every possible step worked out once, so unsqueezing is quick enough to do while you talk.
_CHANGE = [[_change(step, code) for code in range(16)] for step in _STEP]
_NEXT = [[max(0, min(88, index + move)) for move in _MOVE] for index in range(89)]


class Unsqueezer:
    """Undoes the firmware's Squeezer (IMA ADPCM)."""

    def __init__(self):
        self.last = self.index = 0

    def samples(self, data):
        last, index, out = self.last, self.index, array("h")
        for byte in data:
            for code in (byte & 15, byte >> 4):
                last += _CHANGE[index][code]
                if last > 32767:
                    last = 32767
                elif last < -32768:
                    last = -32768
                index = _NEXT[index][code]
                out.append(last)
        self.last, self.index = last, index
        return out.tobytes()


class Link:
    """Takes bytes, in pieces of any size, and gives back what happened as (event, value) pairs.

    start: the button is held        piece: the next bit of sound      sound: the whole recording
    damaged: a recording was lost    approve: the mic wants a button press
    line, enter, bullet: 1, 2 or 3 short presses                       sleep: nobody used it for a while
    status: (mic, battery volts)     mic: its lasting key, by USB only
    """

    def __init__(self):
        self.data = bytearray()
        self.stop()

    def stop(self):
        self.want = 0  # bytes of sound still to come in this piece
        self.sound = None  # the recording that is arriving, while the button is held
        self.unsqueezer = None
        self.size = self.checksum = 0

    def feed(self, new):
        self.data += new
        events = []
        while True:
            if self.want:
                if len(self.data) < self.want:
                    return events
                self._piece(events)
                continue
            end = self.data.find(b"\n")
            if end < 0:
                del self.data[:-500]  # noise without line ends must not pile up
                return events
            line = self.data[:end].decode("ascii", "replace").strip()
            del self.data[: end + 1]
            signal = _SIGNAL.search(line)
            if signal:
                self._signal(signal, events)

    def _piece(self, events):
        piece = bytes(self.data[: self.want])
        del self.data[: self.want]
        self.want = 0
        if self.sound is None:
            return  # connected in the middle of a recording
        self.size += len(piece)
        self.checksum = zlib.crc32(piece, self.checksum)
        if self.unsqueezer:
            piece = self.unsqueezer.samples(piece)
        self.sound += piece
        events.append(("piece", piece))

    def _signal(self, signal, events):
        text, key, mic, volts, kind, size, total, checksum = signal.groups()
        if kind:
            self.want = min(int(size), 1024)
            return
        if text.startswith("END"):
            if self.sound is not None:
                complete = self.size == int(total) and self.checksum == int(checksum, 16)
                events.append(("sound", bytes(self.sound)) if complete else ("damaged", None))
            self.stop()
            return
        if self.sound is not None:  # anything else means that the end got lost
            events.append(("damaged", None))
            self.stop()
        if text.startswith("START"):
            self.sound = bytearray()
            self.unsqueezer = Unsqueezer() if text.endswith("SQUEEZED") else None
            events.append(("start", None))
        elif mic:
            events.append(("status", (mic, float(volts))))
        elif key:
            events.append(("mic", key))
        else:
            events.append((text.lower(), None))
