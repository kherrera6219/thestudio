"""What the API answers about the narration, the sound effects and the score."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from pydantic import Field


class SoundMoment(TypedDict):
    at_s: Annotated[float, Field(description="The second of the clip at which it starts.")]
    sound: str
    seconds: float
    level: Annotated[str, Field(description="`soft`, `normal` or `loud`.")]


class SoundSpotting(TypedDict):
    """What the Sound Effects role found in a shot's clip."""

    id: str
    asset_id: Annotated[str, Field(description="The clip it is about; empty for a still.")]
    from_s: float
    to_s: float
    background: str
    moments: list[SoundMoment]
    watched: Annotated[bool, Field(description="False when only the description was known.")]
    at: str


class NarrationReport(TypedDict, total=False):
    status: str
    lines_planned: int
    lines_made: int | None
    lines_existing: int | None
    voice: str | None
    problems: list[Any] | None
    long_lines: list[Any] | None
    spent_usd: float


class SoundReport(TypedDict, total=False):
    effects_made: int | None
    effects_timed: Annotated[
        int | None, Field(description="Those of them that start at a moment seen in the clip.")
    ]
    effects_existing: int | None
    shots_watched: Annotated[
        int | None, Field(description="Clips the Sound Effects role watched in this run.")
    ]
    score: str | None
    skipped: list[str] | None
    problems: list[Any] | None
    spent_usd: float
