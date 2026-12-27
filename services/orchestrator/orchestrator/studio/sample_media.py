"""Sample pictures and sounds, made with the standard library alone. Pure.

The orchestrator image has no FFmpeg, so sample mode's stills and sounds are written here
byte by byte. The same prompt always gives the same bytes. Sample clips come from the render
worker (``render_worker/sample_clip.py``).
"""

from __future__ import annotations

import array
import hashlib
import io
import math
import struct
import sys
import wave
import zlib
from typing import Final

LABEL: Final[str] = "SAMPLE"
SAMPLE_RATE: Final[int] = 16_000
# Shapes a sample picture or clip can have, with the size of the picture.
FRAME_SIZES: Final[dict[str, tuple[int, int]]] = {
    "16:9": (640, 360),
    "9:16": (360, 640),
    "1:1": (480, 480),
}
# Five by seven dots per letter, one number per row.
_GLYPHS: Final[dict[str, tuple[int, ...]]] = {
    "S": (0b01111, 0b10000, 0b10000, 0b01110, 0b00001, 0b00001, 0b11110),
    "A": (0b01110, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),
    "M": (0b10001, 0b11011, 0b10101, 0b10101, 0b10001, 0b10001, 0b10001),
    "P": (0b11110, 0b10001, 0b10001, 0b11110, 0b10000, 0b10000, 0b10000),
    "L": (0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b10000, 0b11111),
    "E": (0b11111, 0b10000, 0b10000, 0b11110, 0b10000, 0b10000, 0b11111),
}
_DOT: Final[int] = 5  # pixels per dot
# Whole numbers of cycles a second, so one second of sound repeats without a click.
_CHORDS: Final[dict[str, tuple[int, ...]]] = {
    "voice": (180, 360),
    "music": (220, 277, 330),
    "sfx": (90, 610),
}


def seed_for(*parts: object) -> str:
    """The digest that decides how a sample looks and sounds."""
    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(seed: str, aspect_ratio: str) -> bytes:
    """A flat picture in a color from ``seed``, with SAMPLE across the middle."""
    width, height = FRAME_SIZES[aspect_ratio]
    ink, paper = b"\xff\xff\xff", bytes(40 + b // 2 for b in bytes.fromhex(seed[:6]))
    letters = len(LABEL) * 6 - 1
    left, top = (width - letters * _DOT) // 2, (height - 7 * _DOT) // 2
    blank = b"\x00" + paper * width
    rows = [blank] * height
    for dot_row in range(7):
        dots = "0".join(f"{_GLYPHS[letter][dot_row]:05b}" for letter in LABEL)
        words = b"".join((ink if dot == "1" else paper) * _DOT for dot in dots)
        row = b"\x00" + paper * left + words + paper * (width - left - letters * _DOT)
        start = top + dot_row * _DOT
        rows[start : start + _DOT] = [row] * _DOT
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"".join(
        [
            b"\x89PNG\r\n\x1a\n",
            _chunk(b"IHDR", header),
            _chunk(b"tEXt", b"Comment\x00" + LABEL.encode("ascii")),
            _chunk(b"IDAT", zlib.compress(b"".join(rows), 9)),
            _chunk(b"IEND", b""),
        ]
    )


def wav(seed: str, kind: str, duration_s: float) -> bytes:
    """A quiet chord, ``duration_s`` long, whose pitch comes from ``seed``."""
    shift = int(seed[:2], 16) // 8
    tones = [tone + shift for tone in _CHORDS[kind]]
    level = 9000 / len(tones)
    second = array.array(
        "h",
        (
            round(level * sum(math.sin(math.tau * tone * n / SAMPLE_RATE) for tone in tones))
            for n in range(SAMPLE_RATE)
        ),
    )
    if sys.byteorder == "big":  # WAV samples are little-endian
        second.byteswap()
    frames = max(1, round(duration_s * SAMPLE_RATE))
    repeats = -(-frames // SAMPLE_RATE)
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(SAMPLE_RATE)
        sound.writeframes((second.tobytes() * repeats)[: frames * 2])
    return out.getvalue()
