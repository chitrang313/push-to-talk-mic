"""Getting the speech models, from a pretended website."""

import dataclasses
import hashlib
import http.server
import os
import random
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
import model
from problem import Problem


class Website(http.server.BaseHTTPRequestHandler):
    data = random.Random(2).randbytes(1_500_000)
    breaks = 0
    asked = []

    def do_GET(self):
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        Website.asked.append(start)
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", len(self.data) - start)
        self.end_headers()
        end = start + 600_000 if Website.breaks else len(self.data)
        Website.breaks = max(0, Website.breaks - 1)
        self.wfile.write(self.data[start:end])  # then the connection ends, too early if it breaks

    def log_message(self, *_):
        pass


RIGHT = dataclasses.replace(
    model.MODELS["small"], file="test.bin", size=len(Website.data), sha256=hashlib.sha256(Website.data).hexdigest()
)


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

    def files(self):
        return [p.name for p in self.folder.iterdir()]

    def download(self, wanted=RIGHT, go_on=lambda: True):
        self.progress = []
        with mock.patch.object(time, "sleep"):
            return wanted.download(self.progress.append, go_on, self.folder, f"http://127.0.0.1:{self.server.server_port}/")

    def test_download(self):
        self.assertIsNone(RIGHT.find(self.folder))
        self.assertEqual(self.download().read_bytes(), Website.data)
        self.assertEqual(self.progress[-1], 1.0)
        self.assertEqual(RIGHT.find(self.folder), self.folder / "test.bin")
        self.assertEqual(self.files(), ["test.bin"])

    def test_carries_on_after_a_break(self):
        Website.breaks = 2
        self.assertEqual(self.download().read_bytes(), Website.data)
        self.assertEqual(Website.asked, [0, 600_000, 1_200_000])

    def test_cancel_keeps_what_is_here(self):
        self.assertIsNone(self.download(go_on=lambda: len(self.progress) < 3))
        here = round(RIGHT.part(self.folder) * RIGHT.size)
        self.assertEqual((here, self.files()), (3 << 18, ["test.bin.part"]))
        self.assertEqual(self.download().read_bytes(), Website.data)
        self.assertEqual(Website.asked, [0, here])

    def test_everything_is_here_but_not_checked_yet(self):
        self.folder.mkdir()
        (self.folder / "test.bin.part").write_bytes(Website.data)
        self.assertEqual(self.download().read_bytes(), Website.data)
        self.assertEqual(Website.asked, [])

    def test_uses_a_model_that_is_here_already(self):
        elsewhere = self.folder.parent / "Downloads"
        elsewhere.mkdir()
        right, damaged, other = (elsewhere / name for name in ("a.bin", "b.bin", "c.bin"))
        right.write_bytes(Website.data)
        damaged.write_bytes(Website.data[:-1] + b"?")
        other.write_bytes(b"something else")
        self.assertIsNone(RIGHT.reuse(self.folder, [other, damaged, elsewhere / "gone"]))
        for link in (os.link, mock.Mock(side_effect=OSError("on another disk"))):
            with mock.patch.object(os, "link", link):
                self.assertEqual(RIGHT.reuse(self.folder, [damaged, right]).read_bytes(), Website.data)
            self.assertEqual(self.files(), ["test.bin"])
        right.unlink()  # tidying up the Downloads folder does no harm
        self.assertEqual(RIGHT.find(self.folder).read_bytes(), Website.data)

    def test_damaged_file_is_thrown_away(self):
        with self.assertRaises(Problem):
            self.download(dataclasses.replace(RIGHT, sha256="0" * 64))
        self.assertEqual(self.files(), [])


class ChoiceTest(unittest.TestCase):
    def test_best_for_this_computer(self):
        self.assertEqual([model.best_model(gb) for gb in (0, 1, 2, 6)], ["small", "small", "medium", "medium"])
        self.assertGreaterEqual(model.graphics_memory(), 0)

    def test_every_model_is_complete(self):
        for m in model.MODELS.values():
            self.assertEqual((len(m.sha256), m.file[-4:]), (64, ".bin"))
            self.assertTrue(all(1 <= score <= 3 for score in (m.speed, m.english, m.hindi)))


if __name__ == "__main__":
    unittest.main()
