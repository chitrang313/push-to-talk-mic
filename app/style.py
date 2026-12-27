"""The colours and letters of the app. They come from the board: green mask, gold pads, a white label."""

import sys

MASK, TRACE, SILK, DIM = "#0E3A35", "#1D5A50", "#EFF5EF", "#A6C6BC"  # board, copper under it, print, faint print
GOLD, INK, FAINT_INK = "#E2B24C", "#12302C", "#55736C"
LIGHTS = {"green": "#5BDB8C", "red": "#FF5547", "gold": GOLD, "blue": "#62B0FF", "yellow": "#FFCB45", "off": "#35706A"}
if sys.platform == "darwin":
    FONT, TEXT_FONT, HAND = "DIN Alternate", "Helvetica Neue", "pointinghand"
else:
    FONT, TEXT_FONT, HAND = "Bahnschrift", "Segoe UI", "hand2"
