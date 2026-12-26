"""What every area uses: the error answer and the small shared shapes."""

from __future__ import annotations

from typing import Annotated, Any, NotRequired, TypedDict

from pydantic import Field


class ErrorInfo(TypedDict):
    """What went wrong, for a program and for a person. ``docs/ERROR_CODES.md`` has the codes."""

    code: Annotated[str, Field(description="Stable. Never changes its meaning.")]
    message: str
    next_step: Annotated[str, Field(description="What a person can do about it.")]
    request_id: Annotated[str, Field(description="Finds the request in the logs.")]


class ErrorAnswer(TypedDict):
    """The body of every error answer."""

    detail: Annotated[
        Any, Field(description="A text, or more about this error. For a 422: the wrong fields.")
    ]
    error: ErrorInfo


class RunStarted(TypedDict):
    """Work that goes on in the background."""

    production_id: str
    running: bool
    status: str


class StepStarted(TypedDict):
    """A slow step that was not waited for. It keeps its result where a read finds it."""

    production_id: str | None
    kind: str
    running: bool
    status: str


class Terms(TypedDict, total=False):
    """A provider's terms, as they were on the day they were read."""

    label: str
    commercial_use: str
    terms_url: str
    checked_on: str


class StoragePolicy(TypedDict):
    limits_mb: dict[str, float]
    retention_days: float
    problems: Annotated[
        NotRequired[list[str]],
        Field(
            description="Mistakes in the storage settings. Nothing is deleted while any is here."
        ),
    ]


class RightsFlag(TypedDict, total=False):
    kind: str
    name: str
    reason: str


class RightsReview(TypedDict, total=False):
    """Legal's verdict on one exact text."""

    clear: bool
    checked_by: str
    digest: str
    flags: list[RightsFlag]
    model: str | None
    phrase_flags: list[str]
