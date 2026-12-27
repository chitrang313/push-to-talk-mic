import math
import random
import sys
import unittest
import zlib
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from link import _MOVE, _STEP, Link, Unsqueezer


def squeeze(samples):
    """The firmware's Squeezer, for making test data."""
    last = index = 0
    codes = []
    for sample in samples:
        step, difference = _STEP[index], sample - last
        code, difference = (8, -difference) if difference < 0 else (0, difference)
        change = step >> 3
        for bit in (4, 2, 1):
            if difference >= step:
                code |= bit
                difference -= step
                change += step
            step >>= 1
        last = max(-32768, min(32767, last + (-change if code & 8 else change)))
        index = max(0, min(88, index + _MOVE[code]))
        codes.append(code)
    return bytes(low | high << 4 for low, high in zip(codes[::2], codes[1::2]))


VOICE = array("h", (int(9000 * math.sin(i / 9) * math.sin(i / 900)) for i in range(16000)))


def recording(data, kind="S", start="@START", size=320, lose=None):
    out = [f"{start}\n".encode()]
    for i in range(0, len(data), size):
        piece = data[i : i + size]
        if i != lose:
            out.append(b"@%s %d\n" % (kind.encode(), len(piece)) + piece)
    return b"".join(out) + b"@END %d %08X\n" % (len(data), zlib.crc32(data))


class LinkTest(unittest.TestCase):
    def heard(self, data, link=None, size=None):
        """What the app hears if the data arrives in pieces of this size, or of any size."""
        link, events, i = link or Link(), [], 0
        while i < len(data):
            step = size or random.randint(1, 700)
            events += link.feed(data[i : i + step])
            i += step
        return events

    def test_recording_arrives_the_same_in_any_pieces(self):
        for size in (1, 7, 333, 5000, None):
            events = self.heard(recording(VOICE.tobytes()), size=size)
            self.assertEqual(events[0], ("start", None))
            self.assertEqual(events[-1], ("sound", VOICE.tobytes()))
            pieces = [value for event, value in events if event == "piece"]
            self.assertEqual(b"".join(pieces), VOICE.tobytes())
            self.assertTrue(all(len(piece) % 2 == 0 for piece in pieces), "a sample was cut in half")

    def test_squeezed_recording_sounds_the_same(self):
        events = self.heard(recording(squeeze(VOICE), "Q", "@START SQUEEZED", 480))
        self.assertEqual(events[-1][0], "sound")
        back = array("h", events[-1][1])
        self.assertEqual(len(back), len(VOICE))
        noise = sum((a - b) ** 2 for a, b in zip(VOICE, back)) / sum(a * a for a in VOICE)
        self.assertLess(noise, 0.001)

    def test_unsqueezer_stays_inside_16_bits(self):
        Unsqueezer().samples(bytes([0x77] * 5000 + [0xFF] * 5000))

    def test_lost_piece_is_noticed(self):
        events = self.heard(recording(VOICE.tobytes(), lose=640))
        self.assertEqual(events[-1], ("damaged", None))

    def test_lost_end_is_noticed(self):
        data = recording(VOICE.tobytes())
        events = self.heard(data[: data.index(b"@END")] + b"@ENTER\n")
        self.assertEqual(events[-2:], [("damaged", None), ("enter", None)])

    def test_connected_in_the_middle(self):
        data = recording(VOICE.tobytes())
        events = self.heard(data[data.index(b"\n") + 1 :] + data)
        self.assertEqual([e for e, _ in events if e != "piece"], ["start", "sound"])

    def test_signals_between_text_for_people(self):
        events = self.heard(b"SOUND | ### | -28 dB\r\n@STATUS OK 3.91\r\nhello@ENTER\n@APPROVE\n@STATUS SIDE 0.00\n@WHAT 1\n")
        self.assertEqual(self.heard(b"@LINE\nBUTTON   3 short presses\r\n@BULLET\n@SLEEP\n"), [("line", None), ("bullet", None), ("sleep", None)])
        self.assertEqual(events, [("status", ("OK", 3.91)), ("enter", None), ("approve", None), ("status", ("SIDE", 0.0))])

    def test_key_of_the_mic(self):
        self.assertEqual(self.heard(b"@MIC " + b"0f" * 32 + b"\n@MIC 0f\n"), [("mic", "0f" * 32)])

    def test_noise_does_not_pile_up(self):
        link = Link()
        self.heard(bytes(random.randrange(11, 256) for _ in range(20000)), link)
        self.assertLess(len(link.data), 1000)


if __name__ == "__main__":
    unittest.main()
