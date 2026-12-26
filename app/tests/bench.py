"""Measures speed and wrong words of the speech program in app/engine. For trying out changes, not a normal test."""

import random
import re
import sys
import time
import wave
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import speech


def words(text):
    return re.findall(r"\w+", text.lower().replace("-", " "))


def wrong_words(said, heard):
    """How many words must be changed, added or removed."""
    said, heard = words(said), words(heard)
    row = list(range(len(heard) + 1))
    for i, a in enumerate(said, 1):
        above, row = row, [i]
        for j, b in enumerate(heard, 1):
            row.append(min(above[j] + 1, row[j - 1] + 1, above[j - 1] + (a != b)))
    return row[-1]


def quiet_in_noise(sound):
    chance = random.Random(3)
    return array("h", (round(s * 0.12 + chance.gauss(0, 105)) for s in array("h", sound))).tobytes()


SAMPLES = []
for name in ("short", "medium", "long"):
    file = Path(__file__).parent / f"speech_{name}"
    with wave.open(str(file.with_suffix(".wav"))) as sound:
        SAMPLES.append((name, file.with_suffix(".txt").read_text("utf-8"), sound.readframes(sound.getnframes())))

RULES = {
    "30 seconds always": None,
    "speech + 9 s": lambda seconds: min(1500, int(seconds * 50) + 450),
    "speech + 5 s": lambda seconds: min(1500, int(seconds * 50) + 250),
    "speech + 2.5 s": lambda seconds: min(1500, int(seconds * 50) + 128),
}

if __name__ == "__main__":
    engine = next(e for e in speech.engines(speech.find_model()) if isinstance(e, speech.WhisperServer))
    engine.start()
    engine.text(bytes(32000), "en")
    for rule, listen_to in RULES.items():
        engine.listen_to = listen_to
        total = 0
        for name, said, sound in SAMPLES:
            for kind, change in (("clean", bytes), ("quiet in noise", quiet_in_noise)):
                start = time.perf_counter()
                heard = " ".join(engine.text(change(sound), "en").split())
                wrong = wrong_words(said, heard)
                total += wrong
                print(f"{rule:18} {name:7}{kind:15}{time.perf_counter() - start:6.1f} s  {wrong} wrong", heard if wrong else "", flush=True)
        print(f"{rule:18} TOTAL {total} wrong\n", flush=True)
    engine.stop()
