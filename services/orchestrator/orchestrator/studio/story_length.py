"""Whether a story fits the length that was asked for, and what a better length costs. Pure.

The first real film had about seven moments in 15 seconds, so each got two: too short to
follow, and still billed as three. The Producer now counts the moments, and when they do not
fit it says so and offers lengths with their prices. The person decides.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, Final

QUESTION_ID: Final[str] = "target_runtime_s"
# A moment needs about this long to be seen and understood.
MOMENT_SECONDS: Final[float] = 4.0
MAX_MOMENTS: Final[int] = 60
OPENING: Final[str] = "One thing about the length:"
# Asked for less than this share of what the story needs, it is tight.
TIGHT: Final[float] = 0.75
STEP_S: Final[int] = 5

Price = Callable[[float], float]


def moments(raw: Any) -> int:
    """The model's count of the story's moments; 0 when it gave none that can be used."""
    try:
        count = int(raw)
    except TypeError, ValueError, OverflowError:
        return 0
    return count if 0 < count <= MAX_MOMENTS else 0


def needed_seconds(count: int) -> int:
    return math.ceil(count * MOMENT_SECONDS / STEP_S) * STEP_S


def is_tight(seconds: float, count: int) -> bool:
    return bool(count) and 0 < seconds < needed_seconds(count) * TIGHT


def _words(seconds: float, price: Price, note: str = "") -> str:
    usd = price(seconds)
    cost = f" (about ${math.ceil(usd)})" if usd > 0 else ""
    return f"{seconds:g} seconds{note}{cost}"


def question(asked: float, count: int, price: Price) -> dict[str, Any]:
    """The length card: what was asked for, what the story needs, and one between."""
    needed = needed_seconds(count)
    between = round((asked + needed) / 2 / STEP_S) * STEP_S
    best = _words(needed, price)
    options = [_words(asked, price, ", as you asked")]
    if asked + STEP_S <= between <= needed - STEP_S:
        options.append(_words(between, price))
    return {
        "id": QUESTION_ID,
        "question": "How long should it be, so that the story fits?",
        "recommended_default": best,
        "options": [*options, best],
        "impact": "In a shorter film each moment gets less time, or some have to go. A longer "
        "one costs more.",
    }


def sentence(asked: float, count: int) -> str:
    return (
        f"{OPENING} I count about {count} moments in this story, and each "
        f"needs around {MOMENT_SECONDS:g} seconds to be followed. {asked:g} seconds is tight "
        f"for that; about {needed_seconds(count)} would tell it well."
    )
