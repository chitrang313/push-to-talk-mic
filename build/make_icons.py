"""Draws the app icon, a gold solder pad on a green board, as icon.ico and icon.icns. Needs no libraries."""

import math
import struct
import zlib
from pathlib import Path

GREEN, GOLD = (14, 58, 53), (226, 178, 76)


def png(size):
    middle, rows = (size - 1) / 2, bytearray()
    corner, half = size * 0.22, size * 0.46
    cover = lambda radius, far: max(0.0, min(1.0, radius - far + 0.5))
    for y in range(size):
        rows.append(0)
        for x in range(size):
            dx, dy = abs(x - middle), abs(y - middle)
            board = cover(corner, math.hypot(max(0, dx - half + corner), max(0, dy - half + corner)))
            far = math.hypot(dx, dy)
            gold = cover(size * 0.29, far) - cover(size * 0.145, far)
            rows += bytes(round(g + (o - g) * gold) for g, o in zip(GREEN, GOLD)) + bytes([round(255 * board)])
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    head = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head) + part(b"IDAT", zlib.compress(bytes(rows), 9)) + part(b"IEND", b"")


here = Path(__file__).parent
sizes = (16, 24, 32, 48, 64, 128, 256)
pictures = [png(size) for size in sizes]
place, table = 6 + 16 * len(sizes), b""
for size, picture in zip(sizes, pictures):
    table += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(picture), place)
    place += len(picture)
(here / "icon.ico").write_bytes(struct.pack("<HHH", 0, 1, len(sizes)) + table + b"".join(pictures))

kinds = {b"ic11": 32, b"ic12": 64, b"ic07": 128, b"ic08": 256, b"ic09": 512, b"ic10": 1024}
blocks = b"".join(kind + struct.pack(">I", len(data) + 8) + data for kind, data in ((k, png(s)) for k, s in kinds.items()))
(here / "icon.icns").write_bytes(b"icns" + struct.pack(">I", len(blocks) + 8) + blocks)
