"""Smooth round pictures. Tk itself draws circles with steps."""

import math
import tkinter as tk


def rgb(colour):
    return [int(colour[i : i + 2], 16) for i in (1, 3, 5)]


def mix(back, colour, much):
    return "#" + "".join(f"{round(b + (c - b) * much):02X}" for b, c in zip(rgb(back), rgb(colour)))


def _photo(width, height, pixels):
    return tk.PhotoImage(data=b"P6 %d %d 255\n" % (width, height) + pixels, format="ppm")


def _circles(size, layers, background):
    fine, middle = 8, (size - 1) / 2
    layers = [(radius, soft, rgb(colour), strength) for radius, soft, colour, strength in layers]
    colours = []  # for every distance from the middle, in steps of 1/8 pixel
    for step in range(int(middle * 1.5 * fine) + 2):
        here = rgb(background)
        for radius, soft, colour, strength in layers:
            cover = max(0.0, min(1.0, (radius - step / fine) / soft + 0.5)) * strength
            here = [h + (c - h) * cover for h, c in zip(here, colour)]
        colours.append(bytes(round(h) for h in here))
    half, rows = (size + 1) // 2, []
    for y in range(half):  # the other three quarters look the same
        row = [colours[int(math.hypot(x - middle, y - middle) * fine + 0.5)] for x in range(half)]
        rows.append(b"".join(row + row[size // 2 - 1 :: -1]))
    return b"".join(rows + rows[size // 2 - 1 :: -1])


def disc(size, layers, background):
    """Circles around the middle. layers: (radius, soft edge, colour, strength), the largest first"""
    return _photo(size, size, _circles(size, layers, background))


def ring(size, layers, radius, thick, start, part, colour, track, background):
    """A ring around a disc. One part of it has another colour. start: 0 is the top. part: 0 to 1"""
    middle = (size - 1) / 2
    colour, track, ground = rgb(colour), rgb(track), rgb(background)
    ends = [(middle + radius * math.sin(a), middle - radius * math.cos(a)) for a in (start * math.tau, (start + part) * math.tau)]
    pixels = bytearray(_circles(size, layers, background))
    for y in range(size):
        for x in range(size):
            far = abs(math.hypot(x - middle, y - middle) - radius)
            if far > thick / 2 + 1:
                continue
            cover = min(1.0, thick / 2 - far + 0.5)
            if cover <= 0:
                continue
            turn = (math.atan2(x - middle, middle - y) / math.tau - start) % 1
            bright = 1.0 if turn <= part else 0.0
            if part and not bright:  # round ends
                bright = max(0.0, min(1.0, thick / 2 - min(math.hypot(x - ex, y - ey) for ex, ey in ends) + 0.5))
            at = (y * size + x) * 3
            pixels[at : at + 3] = bytes(
                round(g + (t + (c - t) * bright - g) * cover) for g, t, c in zip(ground, track, colour)
            )
    return _photo(size, size, bytes(pixels))


def switch(width, height, on, colour, knob, background):
    """A switch like on a phone. With the knob in the same colour, it is a bar with round ends."""
    r, ground, colour, knob = height / 2, rgb(background), rgb(colour), rgb(knob)
    at, pixels = (width - r if on else r), bytearray()
    for y in range(height):
        for x in range(width):
            px, py = x + 0.5, y + 0.5
            track = max(0.0, min(1.0, r - math.hypot(px - max(r, min(width - r, px)), py - r) + 0.5))
            dot = max(0.0, min(1.0, r * 0.74 - math.hypot(px - at, py - r) + 0.5))
            pixels += bytes(round((g + (c - g) * track) * (1 - dot) + k * dot) for g, c, k in zip(ground, colour, knob))
    return _photo(width, height, bytes(pixels))
