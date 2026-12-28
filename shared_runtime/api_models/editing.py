"""Answers of the routes that change a film by hand."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from pydantic import Field

from .reports import CostHold, EstimateReport, StoryboardFrame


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
