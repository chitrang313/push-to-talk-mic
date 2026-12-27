"""The colours and letters of the app.

The top of the window is a signal you can read from far away: your colour while all is well, red while the mic hears
you, yellow when something needs you. The rest of the window stays quiet.
"""

import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Signal:
    back: str
    text: str
    quiet: str  # less important text


@dataclass(frozen=True)
class Colours:
    name: str
    signal: Signal
    page: str  # everything below the signal
    ink: str
    faint: str  # less important text
    line: str
    link: str  # what you can click


LIGHT, HEARS, NEEDS_YOU = "#FFFFFF", Signal("#CF2438", "#FFFFFF", "#FFD6DA"), Signal("#FFC53D", "#2B1D00", "#5E4600")
COLOURS = {
    "blue": Colours("Blue", Signal("#2A3EB1", LIGHT, "#C9D1FA"), "#FFFFFF", "#171D3A", "#5C6484", "#DEE2F1", "#2A3EB1"),
    "plum": Colours("Plum", Signal("#5B2A62", LIGHT, "#E6CDE9"), "#FFFFFF", "#2C1430", "#75617A", "#EADFEC", "#7A3483"),
    "green": Colours("Green", Signal("#0F5A4B", LIGHT, "#BFE0D7"), "#FFFFFF", "#12302C", "#55736C", "#D9E6E1", "#0B6B57"),
    "dark": Colours("Dark", Signal("#2C313D", LIGHT, "#AEB6C8"), "#16181E", "#ECEEF4", "#99A1B3", "#31363F", "#9DB7FF"),
}
now = COLOURS["blue"]

# The same colours as on the mic.
LIGHTS = {"green": "#2FC46F", "red": "#CF2438", "gold": "#F2A71B", "blue": "#2F8CFF", "yellow": "#F2A71B", "off": "#9AA1B5"}
if sys.platform == "darwin":
    FONT, TEXT_FONT, HAND = "DIN Alternate", "Helvetica Neue", "pointinghand"
else:
    FONT, TEXT_FONT, HAND = "Bahnschrift", "Segoe UI", "hand2"


def choose(name):
    global now
    now = COLOURS[name]


def signal(light):
    """The colours at the top while the mic's light has this one."""
    return {"red": HEARS, "yellow": NEEDS_YOU}.get(light, now.signal)
