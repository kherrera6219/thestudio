"""ElevenLabs sound-effects adapter: the studio's sound-effects provider.

Gemini covers image, video, voice and music but has no sound-effects model, so
effects and ambience come from ElevenLabs. Like the other adapters it takes the
API key per call (vault ``elevenlabs_api_key`` or ``ELEVENLABS_API_KEY``) and
never stores it. The HTTP transport is injectable for tests.

Endpoint, as documented on 2026-12-20:

- ``POST {base}/sound-generation?output_format=...`` with header ``xi-api-key``
  and JSON ``text``, ``duration_seconds`` (0.5 to 30), ``prompt_influence``
  (0 to 1), ``loop`` and ``model_id`` (``eleven_text_to_sound_v3``; v2 is
  deprecated and goes away on 2027-03-01). The body of the answer is the audio.
- Billing is 40 credits per second of a timed effect; the planning rate is
  ``sfx_per_second`` in ``STUDIO_RATES_JSON``.
- Commercial use follows the account's plan (see ``PROVIDER_TERMS``).

The base URL, model and output format are configurable
(``STUDIO_ELEVENLABS_BASE_URL``, ``STUDIO_ELEVENLABS_SFX_MODEL``,
``STUDIO_ELEVENLABS_SFX_FORMAT``).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Final

import httpx

from ..media_providers import (
    MediaKind,
    MediaRequest,
    MediaResult,
    ProviderCharged,
    ProviderError,
    ProviderRefusal,
)

PROVIDER: Final[str] = "elevenlabs"
DEFAULT_BASE_URL: Final[str] = "https://api.elevenlabs.io/v1"
DEFAULT_SFX_MODEL: Final[str] = "eleven_text_to_sound_v3"
DEFAULT_FORMAT: Final[str] = "mp3_44100_128"
MIN_SECONDS: Final[float] = 0.5
MAX_SECONDS: Final[float] = 30.0
DEFAULT_PROMPT_INFLUENCE: Final[float] = 0.4
HTTP_TIMEOUT: Final[float] = 120.0

_REFUSAL_WORDS: Final[tuple[str, ...]] = (
    "moderation",
    "safety",
    "policy",
    "prohibited",
    "not allowed",
    "violat",
    "blocked",
)

ClientFactory = Callable[[], httpx.AsyncClient]


def base_url() -> str:
    return (os.getenv("STUDIO_ELEVENLABS_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")


def sfx_model() -> str:
    return os.getenv("STUDIO_ELEVENLABS_SFX_MODEL", "").strip() or DEFAULT_SFX_MODEL


def output_format() -> str:
    return os.getenv("STUDIO_ELEVENLABS_SFX_FORMAT", "").strip() or DEFAULT_FORMAT


def effect_seconds(seconds: float | None) -> float:
    """The effect's length, within what the API accepts."""
    wanted = float(seconds or 5.0)
    return round(max(MIN_SECONDS, min(MAX_SECONDS, wanted)), 2)


def _mime(fmt: str) -> str:
    if fmt.startswith("mp3"):
        return "audio/mpeg"
    if fmt.startswith("wav"):
        return "audio/wav"
    if fmt.startswith("opus"):
        return "audio/ogg"
    return "application/octet-stream"


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT)


class ElevenLabsSfxProvider:
    """Text-to-sound-effects for ambience and effects under each shot."""

    name = PROVIDER
    kinds = frozenset({MediaKind.SFX})

    def __init__(
        self,
        *,
        api_key: str,
        sfx_per_second: float,
        client_factory: ClientFactory | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("an ElevenLabs API key is required")
        self.model = sfx_model()
        self._key = api_key
        self._per_second = max(0.0, float(sfx_per_second))
        self._client_factory = client_factory or _default_client

    def estimate_cost(self, request: MediaRequest) -> float:
        return round(effect_seconds(request.duration_s) * self._per_second, 4)

    async def generate(self, request: MediaRequest) -> MediaResult:
        if request.kind is not MediaKind.SFX:
            raise ValueError("this adapter generates sound effects")
        seconds = effect_seconds(request.duration_s)
        try:
            influence = float(request.options.get("prompt_influence", DEFAULT_PROMPT_INFLUENCE))
        except TypeError, ValueError:
            influence = DEFAULT_PROMPT_INFLUENCE
        body = {
            "text": request.prompt,
            "duration_seconds": seconds,
            "prompt_influence": max(0.0, min(1.0, influence)),
            "loop": bool(request.options.get("loop", False)),
            "model_id": self.model,
        }
        fmt = output_format()
        async with self._client_factory() as client:
            try:
                response = await client.post(
                    f"{base_url()}/sound-generation",
                    params={"output_format": fmt},
                    json=body,
                    headers={"xi-api-key": self._key, "Content-Type": "application/json"},
                )
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
                raise ProviderError(f"ElevenLabs request failed: {exc}") from exc
            except httpx.HTTPError as exc:
                # The request was sent, so ElevenLabs may make the sound and bill it.
                raise ProviderCharged(
                    f"ElevenLabs did not answer: {type(exc).__name__}",
                    cost_usd=self.estimate_cost(request),
                ) from exc
        if response.status_code >= 400:
            text = response.text[:500]
            if response.status_code in {400, 403, 422} and any(
                word in text.lower() for word in _REFUSAL_WORDS
            ):
                raise ProviderRefusal(text)
            raise ProviderError(f"ElevenLabs answered {response.status_code}: {text}")
        if not response.content:
            raise ProviderError("ElevenLabs returned no audio")
        return MediaResult(
            kind=MediaKind.SFX,
            provider=self.name,
            model=self.model,
            asset_uri="",
            duration_s=seconds,
            cost_usd=self.estimate_cost(request),
            metadata={
                "duration_s": seconds,
                "output_format": fmt,
                "billed_characters": response.headers.get("character-cost"),
            },
            content=response.content,
            mime_type=_mime(fmt),
        )
