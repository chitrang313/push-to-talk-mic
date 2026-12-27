"""Decides what the window shows. No drawing here, so every situation can be tested."""

import time
from dataclasses import dataclass

from devices import can_restart_bluetooth
from model import FIRST, MODELS

READY, TALK, WORK, ASK, FAULT, NONE = "green", "red", "gold", "blue", "yellow", "off"

MIC_FAULTS = {
    "NODATA": ("No signal from the microphone", "Check its SD, SCK, WS and VDD wires."),
    "STUCK": ("The microphone sends a stuck signal", "Check its SD wire and its GND wire."),
    "SIDE": ("The microphone uses the wrong side", "Connect its L/R pin to GND."),
}

PRESSED = {"line": "New line", "enter": "Enter pressed", "bullet": "Bullet point"}  # 1, 2 and 3 short presses

# A lithium cell's volts and how full it is then, while the board uses a little power.
_FULL = ((4.15, 100), (4.05, 90), (3.97, 80), (3.90, 70), (3.83, 60), (3.78, 50), (3.74, 40), (3.70, 30), (3.65, 20),
         (3.55, 10), (3.40, 5), (3.20, 0))  # fmt: skip


def battery_percent(volts):
    """An estimate from the voltage, or None if there is no battery."""
    if volts < 2.5:
        return None
    if volts >= _FULL[0][0]:
        return 100
    for (high, more), (low, less) in zip(_FULL, _FULL[1:]):
        if volts >= low:
            return round(less + (more - less) * (volts - low) / (high - low))
    return 0


@dataclass
class View:
    light: str  # the colour of the light, the same as on the mic
    title: str
    hint: str = ""
    step: str = ""  # listening, converting or typed
    button: str = ""  # something the user can click
    part: float | None = None  # 0 to 1, how much is downloaded


class State:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.connection = "searching"
        self.asleep = False
        self.activity = ""  # the latest thing that happened, and when
        self.since = now()
        self.ready = False  # speech to text is loaded
        self.mic, self.battery = "WAIT", None  # how full it is in percent, None without a battery
        self.model = None  # the speech model in use
        self.wanted = FIRST  # the one that is being downloaded
        self.download = None  # 0 to 1, how much of that is here
        self.cancelled = False
        self.seconds = 0.0
        self.problem = None

    def on(self, event, value):
        if event == "connection":
            if value not in ("USB", "Bluetooth"):
                self.mic, self.battery = "WAIT", None
                if self.activity in ("listening", "approve"):
                    self._now_doing("")
            else:
                self.asleep = False
            self.connection = value
        elif event == "asleep":
            self.asleep = True
        elif event == "activity":
            if value == "starting":
                self.ready = False
            elif value == "ready":
                self.ready = True
            else:
                self._now_doing(value)
        elif event in ("download", "no model"):
            self.wanted, self.download = value or (self.wanted, None)
            self.cancelled = event == "no model"
        elif event == "model":
            self.model = value
        elif event == "status":
            self.mic, volts = value
            self._follow_battery(battery_percent(volts))
            if self.activity == "approve":
                self._now_doing("")
        elif event == "text":
            self.seconds = value[1]
        elif event == "problem":
            self.problem = value
            self._now_doing("problem")

    def _now_doing(self, activity):
        self.activity, self.since = activity, self.now()

    def _follow_battery(self, percent):
        """The voltage drops a little while the mic sends, and comes back. Show only a real change."""
        if None in (percent, self.battery) or percent <= self.battery - 2 or percent >= self.battery + 5:
            self.battery = percent

    @property
    def connected(self):
        return self.connection in ("USB", "Bluetooth")

    def view(self):
        age = self.now() - self.since
        doing = self.activity
        if doing == "listening":
            return View(TALK, "Listening", "Let go when you finish.", "listening")
        if doing == "converting":
            return View(WORK, "Converting", "Turning your voice into text.", "converting")
        if doing == "typed" and age < 3:
            return View(READY, "Typed", f"It took {self.seconds:.1f} seconds.", "typed")
        if doing in PRESSED and age < 2:
            return View(READY, PRESSED[doing], "", "typed")
        if doing == "nothing" and age < 5:
            return View(FAULT, "No speech heard", "Hold the button while you talk, close to the mic.")
        if doing == "problem" and age < 12:
            return View(FAULT, *self.problem)
        if not self.connected:
            return self._not_connected()
        if doing == "approve":
            return View(ASK, "Press the button on your mic", "That allows this computer to use it.")
        if self.download is not None and not self.ready:
            if self.cancelled:
                return View(ASK, "Speech model missing", self._missing_text(), button="Download", part=self.download)
            return View(WORK, "Downloading the speech model", self._download_text() + " This happens only once.",
                        button="Cancel", part=self.download)  # fmt: skip
        if not self.ready:
            return View(WORK, "Getting ready", "Loading the speech model.")
        if self.mic in MIC_FAULTS:
            return View(FAULT, *MIC_FAULTS[self.mic])
        return View(READY, "Ready", "Hold the button and talk. Press twice for Enter.")

    def _download_text(self):
        return f"{self.download:.0%} of {MODELS[self.wanted].mb} MB."

    def _missing_text(self):
        size = MODELS[self.wanted].mb
        here = round(self.download * size)
        size = f"{here} of {size} MB are here already." if here else f"It is {size} MB."
        return "The app needs it to turn your voice into text. " + size

    def _not_connected(self):
        if self.connection == "no bluetooth":
            return View(NONE, "Plug in the USB cable", "This computer has no Bluetooth, or it is switched off.")
        if self.connection == "bluetooth stuck":
            return View(FAULT, "Bluetooth does not answer", "Switch it off and on, or plug in the USB cable.",
                        button="Restart Bluetooth" if can_restart_bluetooth else "")  # fmt: skip
        if self.connection == "restarting":
            return View(WORK, "Restarting Bluetooth", "This takes a few seconds.")
        if self.connection == "other mic":
            return View(FAULT, "This is a different mic", "Is it yours? Plug it in by USB once, or see Settings, App, Connect by, Use a new mic.")
        if self.connection == "usb busy":
            return View(FAULT, "The USB port is busy", "Close the other program that uses it, such as Arduino IDE.")
        if self.asleep:
            return View(NONE, "Your mic is asleep", "Press its button to wake it up.")
        return View(NONE, "Looking for your mic", "Press its button, switch it on, or plug in its USB cable.")

    def note(self):
        """A second line of news, while the title is about something else. With a button, or "" for none."""
        if self.ready or self.connected:
            return "", ""
        if self.download is None:
            return "Loading the speech model.", ""
        if self.cancelled:
            return "The speech model is missing.", "Download"
        return f"Speech model: {self._download_text()}", "Cancel"
