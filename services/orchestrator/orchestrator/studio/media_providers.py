"""Swappable media generation providers: image, video, voice, music, sound effects.

The best generation model changes every few months, so every provider sits
behind one small interface and is chosen by configuration, the way
``llm_delegation`` routes text models. Provider adapters for specific cloud
APIs plug in by registering a ``MediaProvider``.

Like the LLM layer, routing fails closed: asking for a kind with no
configured provider raises instead of guessing.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable


class MediaKind(StrEnum):
    IMAGE = "image"
    VIDEO = "video"
    VOICE = "voice"
    MUSIC = "music"
    SFX = "sfx"


@dataclass(frozen=True, slots=True)
class MediaRequest:
    kind: MediaKind
    prompt: str
    duration_s: float | None = None
    aspect_ratio: str | None = None
    reference_assets: tuple[str, ...] = ()
    style: str = ""
    seed: int | None = None
    options: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MediaResult:
    kind: MediaKind
    provider: str
    model: str
    asset_uri: str
    duration_s: float | None
    cost_usd: float
    metadata: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class MediaProvider(Protocol):
    name: str
    model: str
    kinds: frozenset[MediaKind]

    def estimate_cost(self, request: MediaRequest) -> float: ...

    async def generate(self, request: MediaRequest) -> MediaResult: ...


class DryRunProvider:
    """Generates nothing and calls no network: returns a deterministic placeholder.

    Used for planning, cost previews and tests before real providers are wired.
    """

    def __init__(
        self,
        *,
        kinds: frozenset[MediaKind] | None = None,
        cost_per_second_usd: float = 0.0,
        cost_per_item_usd: float = 0.0,
        name: str = "dry-run",
        model: str = "placeholder",
    ) -> None:
        self.name = name
        self.model = model
        self.kinds = kinds or frozenset(MediaKind)
        self._per_second = cost_per_second_usd
        self._per_item = cost_per_item_usd

    def estimate_cost(self, request: MediaRequest) -> float:
        seconds = request.duration_s or 0.0
        return round(self._per_item + self._per_second * seconds, 4)

    async def generate(self, request: MediaRequest) -> MediaResult:
        digest = hashlib.sha256(
            f"{request.kind}|{request.prompt}|{request.seed}".encode()
        ).hexdigest()[:16]
        extension = {"image": "png", "video": "mp4"}.get(request.kind.value, "wav")
        return MediaResult(
            kind=request.kind,
            provider=self.name,
            model=self.model,
            asset_uri=f"dryrun://{request.kind.value}/{digest}.{extension}",
            duration_s=request.duration_s,
            cost_usd=self.estimate_cost(request),
            metadata={"dry_run": True},
        )


class MediaProviderRegistry:
    """Holds the provider chosen for each media kind."""

    def __init__(self) -> None:
        self._by_kind: dict[MediaKind, MediaProvider] = {}

    def register(self, provider: MediaProvider, *, kinds: list[MediaKind] | None = None) -> None:
        for kind in kinds or sorted(provider.kinds):
            if kind not in provider.kinds:
                raise ValueError(f"{provider.name} does not generate {kind.value}")
            self._by_kind[kind] = provider

    def provider_for(self, kind: MediaKind) -> MediaProvider:
        try:
            return self._by_kind[kind]
        except KeyError as exc:
            raise LookupError(
                f"No provider is configured for {kind.value}; set one in Settings."
            ) from exc

    def configured_kinds(self) -> list[MediaKind]:
        return sorted(self._by_kind)

    def estimate(self, request: MediaRequest) -> float:
        return self.provider_for(request.kind).estimate_cost(request)

    async def generate(self, request: MediaRequest) -> MediaResult:
        return await self.provider_for(request.kind).generate(request)


def dry_run_registry() -> MediaProviderRegistry:
    """A registry with the dry-run provider bound to every kind."""
    registry = MediaProviderRegistry()
    registry.register(DryRunProvider())
    return registry
