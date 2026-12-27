import random
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from array import array
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
import speech
from problem import Problem
from settings import Settings

with wave.open(str(Path(__file__).parent / "speech_medium.wav")) as file:
    VOICE = file.readframes(file.getnframes())


def noise(seconds, loud):
    chance = random.Random(1)
    return array("h", (round(chance.gauss(0, loud)) for _ in range(int(16000 * seconds)))).tobytes()


class SoundTest(unittest.TestCase):
    def test_speech_is_heard(self):
        self.assertTrue(speech.has_speech(VOICE))

    def test_very_quiet_speech_in_noise_is_heard(self):
        room = array("h", noise(len(VOICE) / 32000 + 1, 100))
        self.assertTrue(speech.has_speech(array("h", (v // 10 + r for v, r in zip(array("h", VOICE), room))).tobytes()))

    def test_noise_silence_and_short_presses_are_not_speech(self):
        for loud in (0, 30, 100, 1500):
            self.assertFalse(speech.has_speech(noise(3, loud)), loud)
        self.assertFalse(speech.has_speech(VOICE[16000:22000]))
        self.assertFalse(speech.has_speech(b""))

    def test_notes_about_noise_are_not_text(self):
        for text in (".", " ... ", "*wind blowing*", "[Music]", "(coughs) *throwing* .", ""):
            self.assertEqual(speech.speech_only(text), "", text)
        for text in ("Hello.", "मुझे कल सुबह उठना है।", "Press (twice) for Enter", "42"):
            self.assertEqual(speech.speech_only(f"  {text}\n"), text)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class EndTogether(unittest.TestCase):
    def test_the_speech_program_ends_when_the_app_crashes(self):
        app = (
            "import subprocess, sys, os; sys.path.insert(0, sys.argv[1]); import speech\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; print(1, flush=True); time.sleep(20)'])\n"
            "speech.end_with_app(child); os._exit(1)"
        )
        start = time.monotonic()  # the pipe stays open for as long as the child runs
        subprocess.run([sys.executable, "-c", app, str(Path(speech.__file__).parent)], stdout=subprocess.PIPE)
        self.assertLess(time.monotonic() - start, 10)


class LanguageTest(unittest.TestCase):
    """The chances are real ones, from Whisper's medium model."""

    def test_heard_language(self):
        for chances, last, right in (
            ({"en": 0.99}, "hi", "en"),
            ({"hi": 0.49, "en": 0.35}, "en", "hi"),
            ({"en": 0.77, "hi": 0.043}, "en", "hi"),  # "mujhko khaana hai" became "I'll eat my food."
            ({"zh": 0.71, "en": 0.13}, "hi", "hi"),
            ({"zh": 0.71, "en": 0.13}, "en", "en"),
            ({"en": 0.69}, "en", "en"),  # "Yes." in noise
            ({}, "hi", "hi"),
        ):
            self.assertEqual(speech.heard_language(chances, last), right, chances)

    def test_your_words_only_where_they_help(self):
        server, bodies = speech.WhisperServer("program", "model"), []
        server.process = mock.Mock(poll=lambda: None)
        with mock.patch.object(speech.http.client, "HTTPConnection") as connection:
            connection().getresponse().read.return_value = b'{"text": "hello"}'
            connection().request = lambda way, place, body, head: bodies.append(body)
            for language, seconds in (("en", 3), ("en", 1), ("hi", 3)):
                server.text(bytes(32000 * seconds), language, "Ahmedabad, Unity,", True)
        self.assertEqual(["Ahmedabad, Unity.".encode() in b for b in bodies], [True, False, False])
        self.assertEqual([b'name="translate"\r\n\r\ntrue' in b for b in bodies], [False, False, True])

    def test_asks_again_only_after_a_change(self):
        asked = []

        class Server(speech.WhisperServer):
            chances = {"en": 0.99}

            def _ask(self, sound, language, words, to_english, **options):
                asked.append(language)
                return {"text": language, "language_probabilities": self.chances}

        server = Server("program", "model")
        self.assertEqual((server.text(b"", "auto"), asked), ("en", ["en"]))
        server.chances = {"hi": 0.9}
        self.assertEqual((server.text(b"", "auto"), asked), ("hi", ["en", "en", "hi"]))
        self.assertEqual((server.text(b"", "auto"), asked), ("hi", ["en", "en", "hi", "hi"]))
        self.assertEqual((server.text(b"", "en"), asked[4:]), ("en", ["en"]))


class SettingsTest(unittest.TestCase):
    def test_remembers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a" / "settings.json"
            Settings(path)["language"] = "hi"
            self.assertEqual(Settings(path)["language"], "hi")
            path.write_text("{broken")
            self.assertEqual(Settings(path)["language"], "auto")


if __name__ == "__main__":
    unittest.main()
