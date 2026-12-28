"""Answers of the routes that change a film by hand."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from pydantic import Field

from .files import Asset
from .reports import (
    CostHold,
    EstimateReport,
    LanguageReport,
    PublishingReport,
    StoryboardFrame,
)


class ShotEdited(TypedDict):
    """The film's price and storyboard after one shot was changed."""

    production_id: str
    shot_id: str
    status: Annotated[str, Field(description="`ready`, or `needs_approval` over the cap.")]
    estimate: EstimateReport
    storyboard: list[StoryboardFrame]
    cost_hold: CostHold | None


class StoryboardDrawn(TypedDict):
    production_id: str
    generated: int
    remaining: Annotated[int, Field(description="Shots without a picture.")]
    failed: list[dict[str, Any]]
    storyboard: list[StoryboardFrame]


class TimelineTake(TypedDict):
    asset_id: str
    length_s: float


class TimelineRow(TypedDict):
    """One shot of the cut."""

    shot_id: str
    asset_id: str
    description: str
    spoken: str
    part: Annotated[str, Field(description="Its act and chapter; a shot stays inside them.")]
    still: bool
    length_s: Annotated[float, Field(description="How much footage there is.")]
    in_s: float
    duration_s: float
    enter: Annotated[str, Field(description="`cut`, `fade` or `black`.")]
    enter_s: float
    repair_usd: Annotated[
        float | None, Field(description="What changing the clip costs. None: it can't be.")
    ]
    takes: list[TimelineTake]


class TimelineScore(TypedDict):
    there: bool
    level_db: float
    duck: Annotated[bool, Field(description="Lower while somebody speaks.")]


class Timeline(TypedDict):
    """The film as it would be cut now."""

    production_id: str
    editable: bool
    changed: Annotated[bool, Field(description="A person changed the studio's own cut.")]
    duration_s: float
    items: list[TimelineRow]
    gaps: Annotated[list[str], Field(description="Shots with nothing to show.")]
    music: TimelineScore
    warnings: list[str]


class ShotRepaired(TypedDict):
    """The changed clip, which is the take that plays now."""

    production_id: str
    shot_id: str
    asset: Asset


class LanguageMade(TypedDict):
    production_id: str
    made: LanguageReport


class PublishingSuggested(TypedDict):
    production_id: str
    publishing: PublishingReport
