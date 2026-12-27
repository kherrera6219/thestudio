"""One short test-pattern clip for the studio's free sample mode. Pure.

The clip is a moving test pattern with a tone, tinted by a digest the caller sends, and
SAMPLE burned into its middle, where no master's crop can lose it. The caller's words never
come here: only the digest, a length and a shape do.
"""

from __future__ import annotations

import re
from typing import Final

LABEL: Final[str] = "SAMPLE"
MIN_S: Final[float] = 1.0
MAX_S: Final[float] = 15.0
FPS: Final[int] = 30
MAX_BYTES: Final[int] = 50_000_000
SEED: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")
# The studio's own table is ``orchestrator/studio/sample_media.FRAME_SIZES``.
FRAME_SIZES: Final[dict[str, tuple[int, int]]] = {
    "16:9": (640, 360),
    "9:16": (360, 640),
    "1:1": (480, 480),
}


def size_for(aspect_ratio: str) -> tuple[int, int]:
    """The clip's size, or ValueError for a shape the studio does not make."""
    try:
        return FRAME_SIZES[aspect_ratio]
    except KeyError as exc:
        raise ValueError(f"aspect_ratio must be one of {', '.join(FRAME_SIZES)}") from exc


def command(
    *,
    seed: str,
    duration_s: float,
    aspect_ratio: str,
    label_name: str,
    out: str,
    ffmpeg: str = "ffmpeg",
) -> list[str]:
    """The FFmpeg argv. ``label_name`` is the subtitle file in the working directory."""
    if not SEED.fullmatch(seed):
        raise ValueError("seed must be 64 hexadecimal digits")
    width, height = size_for(aspect_ratio)
    hue = int(seed[:4], 16) % 360
    pitch = 200 + int(seed[4:8], 16) % 400
    # libass sizes SRT text on a 288-line canvas; this keeps the letters one tenth of the
    # short side in every shape.
    size = round(min(width, height) / 10 * 288 / height)
    # 10 is the middle of the frame, in the older numbering that a forced SRT style uses.
    style = f"FontSize={size},Bold=1,Outline=2,Shadow=0,Alignment=10"
    return [
        *(ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"),
        *("-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate={FPS}"),
        *("-f", "lavfi", "-i", f"sine=frequency={pitch}:sample_rate=48000"),
        *("-filter_complex_threads", "1", "-filter_complex"),
        f"[0:v]hue=h={hue},subtitles={label_name}:force_style='{style}',format=yuv420p[v];"
        "[1:a]aformat=channel_layouts=stereo[a]",
        *("-map", "[v]", "-map", "[a]", "-map_metadata", "-1"),
        *("-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-c:a", "aac", "-b:a", "96k"),
        *("-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact"),
        *("-metadata", f"comment={LABEL}", "-movflags", "+faststart"),
        # One thread: with more, x264 does not always write the same bytes.
        *("-threads", "1", "-t", f"{duration_s:.3f}"),
        *("-fs", str(MAX_BYTES), out),
    ]
