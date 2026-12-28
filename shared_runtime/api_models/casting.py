"""Answers of the routes that decide what a film looks like."""

from __future__ import annotations

from typing import Annotated, TypedDict

from pydantic import Field

from .files import Asset
from .reports import OwnLook


class PictureFollowed(TypedDict):
    """The picture that the film follows from now on."""

    production_id: str
    asset: Asset


class SeriesSet(TypedDict):
    production_id: str
    series: str


class LookSet(TypedDict):
    production_id: str
    look: OwnLook | None


class LookChoice(TypedDict):
    id: str
    label: str
    words: str
    colors: Annotated[list[str], Field(description="For the tile that shows the look.")]


class CameraChoice(TypedDict):
    id: str
    label: str
    group: Annotated[str, Field(description="`lens` or `move`.")]
    words: str


class Looks(TypedDict):
    looks: list[LookChoice]
    camera: list[CameraChoice]
