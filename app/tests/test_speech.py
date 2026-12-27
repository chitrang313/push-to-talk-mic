import hashlib
import http.server
import os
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


class Website(http.server.BaseHTTPRequestHandler):
    data = random.Random(2).randbytes(1_500_000)
    breaks = 0
    asked = []

    def do_GET(self):
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        Website.asked.append(start)
        if start >= len(self.data):
            return self.send_error(416)
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", len(self.data) - start)
        self.end_headers()
        end = start + 600_000 if Website.breaks else len(self.data)
        Website.breaks = max(0, Website.breaks - 1)
        self.wfile.write(self.data[start:end])  # then the connection ends, too early if it breaks

    def log_message(self, *_):
        pass


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Website)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "new folder"
        Website.asked, Website.breaks = [], 0

    SHA256 = hashlib.sha256(Website.data).hexdigest()

    def download(self, sha256=SHA256, go_on=lambda: True):
        self.progress = []
        url = f"http://127.0.0.1:{self.server.server_port}/model"
        with mock.patch.object(time, "sleep"):
            return speech.download_model(self.progress.append, go_on, self.folder, url, sha256)

    def test_download(self):
        self.assertEqual(self.download().read_bytes(), Website.data)
        self.assertEqual(self.progress[-1], 1.0)
        self.assertEqual(speech.find_model(self.folder), self.folder / speech.MODEL)
        self.assertEqual([p.name for p in self.folder.iterdir()], [speech.MODEL])

    def test_carries_on_after_a_break(self):
        Website.breaks = 2
        self.assertEqual(self.download().read_bytes(), Website.data)
        self.assertEqual(Website.asked, [0, 600_000, 1_200_000])

    def test_cancel_keeps_what_is_here(self):
        size = len(Website.data)
        self.assertIsNone(self.download(go_on=lambda: len(self.progress) < 3))
        here = round(speech.part_here(self.folder, size) * size)
        self.assertEqual(here, 3 << 18)
        self.assertEqual([p.name for p in self.folder.iterdir()], [speech.MODEL + ".part"])
        self.assertEqual(self.download().read_bytes(), Website.data)
        self.assertEqual(Website.asked, [0, here])

    def test_uses_a_model_that_is_here_already(self):
        elsewhere = self.folder.parent / "Downloads"
        elsewhere.mkdir()
        right, damaged, other = (elsewhere / name for name in ("a.bin", "b.bin", "c.bin"))
        right.write_bytes(Website.data)
        damaged.write_bytes(Website.data[:-1] + b"?")
        other.write_bytes(b"something else")
        options = {"size": len(Website.data), "sha256": self.SHA256}
        self.assertIsNone(speech.reuse_model(self.folder, lambda: [other, damaged, elsewhere / "gone"], **options))
        for link in (os.link, mock.Mock(side_effect=OSError("on another disk"))):
            with mock.patch.object(os, "link", link):
                self.assertEqual(speech.reuse_model(self.folder, lambda: [damaged, right], **options).read_bytes(), Website.data)
            self.assertEqual([p.name for p in self.folder.iterdir()], [speech.MODEL])
        right.unlink()  # tidying up the Downloads folder does no harm
        self.assertEqual(speech.find_model(self.folder).read_bytes(), Website.data)

    def test_damaged_file_is_thrown_away(self):
        with self.assertRaises(Problem):
            self.download("0" * 64)
        self.assertEqual(list(self.folder.iterdir()), [])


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
