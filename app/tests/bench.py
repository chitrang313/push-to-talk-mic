"""Measures speed and wrong words of the speech program in app/engine. For trying out changes, not a normal test.

python bench.py [language [FILE.wav ...]]    each FILE.wav needs a FILE.txt with the words that are said
"""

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
    return re.sub(r"[-.,!?'\"\u0964]", " ", text.lower()).split()  # \u0964 is the Hindi full stop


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


def samples(files):
    for file in files:
        with wave.open(str(file)) as sound:
            yield file.stem, file.with_suffix(".txt").read_text("utf-8"), sound.readframes(sound.getnframes())


# With only 2.5 s more than the speech, Whisper writes short sentences twice.
RULES = {
    "30 seconds always": None,
    "speech + 9 s": lambda seconds: min(1500, int(seconds * 50) + 450),
    "speech + 7 s": lambda seconds: min(1500, int(seconds * 50) + 350),
    "speech + 5 s": lambda seconds: min(1500, int(seconds * 50) + 250),
}

if __name__ == "__main__":
    language = sys.argv[1] if len(sys.argv) > 1 else "en"
    files = [Path(f) for f in sys.argv[2:]] or [Path(__file__).parent / f"speech_{n}.wav" for n in ("short", "medium", "long")]
    engine = next(e for e in speech.engines(speech.find_model()) if isinstance(e, speech.WhisperServer))
    engine.start()
    engine.text(bytes(32000), language)
    for rule, listen_to in RULES.items():
        engine.listen_to = listen_to
        total = 0
        for name, said, sound in samples(files):
            for kind, change in (("clean", bytes), ("quiet in noise", quiet_in_noise)):
                start = time.perf_counter()
                heard = " ".join(engine.text(change(sound), language).split())
                wrong = wrong_words(said, heard)
                total += wrong
                print(f"{rule:18} {name:14}{kind:15}{time.perf_counter() - start:6.1f} s  {wrong} wrong", heard if wrong else "", flush=True)
        print(f"{rule:18} TOTAL {total} wrong\n", flush=True)
    engine.stop()
