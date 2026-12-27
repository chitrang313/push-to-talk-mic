"""The speech models: which ones there are, which one suits this computer, and how to get them."""

import hashlib
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from problem import Problem
from settings import FOLDER

log = logging.getLogger(__name__)

SITE = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/"
NO_DOWNLOAD = "The speech model could not be downloaded"


@dataclass(frozen=True)
class Model:
    name: str
    file: str
    size: int  # bytes
    sha256: str
    about: str
    graphics: float  # GB of graphics memory it needs
    speed: int  # these three: 1 to 3
    english: int
    hindi: int
    translates: bool = False  # Hindi to English

    @property
    def mb(self):
        return round(self.size / 2**20)

    def find(self, folder=FOLDER):
        """Where the model is, or None if it still has to be downloaded."""
        override = os.environ.get("PTT_MODEL")
        for path in filter(None, (override, folder / self.file, Path(__file__).parent / "models" / self.file)):
            if Path(path).exists():
                return Path(path)
        return None

    def _is_right(self, path):
        with open(path, "rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest() == self.sha256

    def _other_copies(self):
        """Where the same file often is already: from another speech program, or downloaded by hand."""
        hub = Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"
        yield from hub.glob("models--ggerganov--whisper.cpp/snapshots/*/" + self.file)
        if sys.platform == "win32":  # a Mac would first ask you for permission to look there
            yield from (Path.home() / "Downloads").glob(self.file.replace(".bin", "*.bin"))

    def reuse(self, folder=FOLDER, copies=None):
        """Saves the download if this computer has the model already. The other file stays as it is."""
        new = folder / (self.file + ".new")
        for path in self._other_copies() if copies is None else copies:
            try:
                if path.stat().st_size != self.size or not self._is_right(path):
                    continue
                folder.mkdir(parents=True, exist_ok=True)
                new.unlink(missing_ok=True)
                try:
                    os.link(path.resolve(), new)  # both names share one file, so it takes no extra space
                except OSError:  # on another disk
                    shutil.copyfile(path, new)
                new.replace(folder / self.file)
                (folder / (self.file + ".part")).unlink(missing_ok=True)
                log.info("took the speech model from %s", path.parent.name)
                return folder / self.file
            except OSError as error:
                log.info("cannot take the speech model from there: %s", type(error).__name__)
                new.unlink(missing_ok=True)
        return None

    def part(self, folder=FOLDER):
        """How much of it an unfinished download has left, 0 to 1."""
        part = folder / (self.file + ".part")
        return min(1.0, part.stat().st_size / self.size) if part.exists() else 0.0

    def download(self, progress, go_on=lambda: True, folder=FOLDER, site=SITE):
        """Gets the model once. Carries on where it stopped, after a break or another day.

        Gives None if go_on() says no. What has arrived by then is kept.
        """
        folder.mkdir(parents=True, exist_ok=True)
        part = folder / (self.file + ".part")
        tries = 0
        while tries < 6:
            if not go_on():
                return None
            have = started = part.stat().st_size if part.exists() else 0
            if have >= self.size:
                break
            request = urllib.request.Request(site + self.file, headers={"Range": f"bytes={have}-"} if have else {})
            try:
                with urllib.request.urlopen(request, timeout=30) as answer:
                    if answer.status != 206:
                        have = 0  # the server starts from the beginning
                    if shutil.disk_usage(folder).free < self.size - have + 200_000_000:
                        raise Problem("Not enough free disk space", f"The speech model needs {self.mb} MB. Free some space.")
                    with open(part, "ab" if have else "wb") as file:
                        while go_on() and (block := answer.read(1 << 18)):
                            file.write(block)
                            have += len(block)
                            progress(min(1.0, have / self.size))
            except urllib.error.HTTPError as error:
                raise Problem(NO_DOWNLOAD, f"The website answered with error {error.code}. The app tries again soon.") from None
            except OSError as error:
                log.info("download: %s", error)
            if have < self.size:
                tries = 0 if have > started else tries + 1  # goes on for as long as it helps
                time.sleep(min(2**tries, 15))
        else:
            raise Problem(NO_DOWNLOAD, "Check the internet connection. The app tries again soon.")
        if not self._is_right(part):
            part.unlink()
            raise Problem("The speech model arrived damaged", "The app downloads it again.")
        part.replace(folder / self.file)
        return folder / self.file


# Measured with an RTX 3050: 0.13, 0.35 and 0.54 s for a sentence. In noise 24, 10 and 7 of 146 English words were wrong.
# With the processor only (Ryzen 5 3600), small needs 2.5 s and medium 11.6 s. Hindi is not measured for all of them yet.
MODELS = {
    "small": Model(
        "Small", "ggml-small-q5_1.bin", 190_085_487, "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb",
        "For any computer. Makes more mistakes.", 0.4, 3, 2, 1),
    "medium": Model(
        "Medium", "ggml-large-v3-turbo-q5_0.bin", 574_041_195, "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
        "Quick and accurate.", 0.8, 2, 3, 2),
    "large": Model(
        "Large", "ggml-large-v3-q5_0.bin", 1_081_140_203, "d75795ecff3f83b5faa89d1900604ad8c780abd5739fae406de19f23ecd98ad1",
        "The most accurate, but slower. Can write English when you speak Hindi.", 1.6, 1, 3, 3, True),
}  # fmt: skip
FIRST = "medium"  # until you choose


def graphics_memory():
    """GB of memory of the best graphics card, or 0 if there is none or it is not known."""
    try:
        if sys.platform == "darwin":  # the graphics part of an M chip can use most of the memory
            return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], timeout=5)) / 2**30 * 0.7
        import winreg

        best = 0
        cards = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, cards) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                try:
                    with winreg.OpenKey(key, winreg.EnumKey(key, i)) as card:
                        best = max(best, winreg.QueryValueEx(card, "HardwareInformation.qwMemorySize")[0])
                except (OSError, TypeError):  # not a card, or one without memory of its own
                    pass
        return best / 2**30
    except (OSError, ValueError, ImportError, subprocess.SubprocessError):
        return 0


def best_model(memory):
    """Which one suits a computer with this many GB of graphics memory."""
    return "medium" if memory >= 1.5 else "small"
