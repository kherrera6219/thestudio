"""How a model gets a clip or a film to watch, and what that costs in tokens. Pure.

The render worker makes a small copy of the video, with its sound. It travels inside the
prompt as a data URL that also says how many pictures a second the model looks at. By default
Gemini looks at one a second, and a throw or a catch falls between two of them. Only Gemini
takes video; the pictures next to it are what another model sees, and show small details.
"""

from __future__ import annotations

import re
from typing import Any, Final

# Gemini takes 24 at most. A thrown ball is seen about four times on its way at this rate.
PICTURES_PER_SECOND: Final[float] = 8.0
# A long film is watched at a lower rate, so that its price stays below a few cents a minute.
MAX_PICTURES: Final[int] = 900
# Gemini 3 and 4 bill 70 for a picture of a video and at most 32 for a second of its sound.
TOKENS_PER_PICTURE: Final[int] = 70
TOKENS_PER_SOUND_SECOND: Final[int] = 32
# Pictures sent next to the video, for what is too small to see in it.
STILLS: Final[int] = 6

_RATE: Final[re.Pattern[str]] = re.compile(r";fps=([\d.]+);seconds=([\d.]+)")


def rate(seconds: float) -> float:
    return round(min(PICTURES_PER_SECOND, MAX_PICTURES / max(1.0, seconds)), 2)


def video_block(label: str, sampled: dict[str, Any]) -> str:
    """The video the render worker sent back, for the prompt; empty when it sent none."""
    b64 = str(sampled.get("video_b64") or "")
    if not b64:
        return ""
    seconds = float((sampled.get("measurements") or {}).get("duration_s") or 0) or 1.0
    head = f"video/mp4;fps={rate(seconds):g};seconds={seconds:.1f}"
    return f"{label}, with its sound: [data:{head};base64,{b64}]"


def split_rate(mime: str) -> tuple[str, float | None]:
    """The plain media type, and how many pictures a second are looked at (video only)."""
    found = _RATE.search(mime)
    return mime.partition(";")[0], float(found[1]) if found else None


def tokens(mime: str) -> int | None:
    """What a video costs to watch; None for everything else."""
    found = _RATE.search(mime)
    if not found:
        return None
    fps, seconds = float(found[1]), float(found[2])
    return round(seconds * (fps * TOKENS_PER_PICTURE + TOKENS_PER_SOUND_SECOND))
