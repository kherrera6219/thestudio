"""xAI Grok Imagine video adapter (build-out PR 11): the studio's second video model.

Like the Gemini adapters it takes the API key per call, so the key arrives from
the vault for one request and is never stored. The HTTP transport is injectable
for tests.

Endpoints follow the xAI API documentation as of 2026-12-25:

- ``POST {base}/videos/generations`` with ``model``, ``prompt``, ``duration``
  (1 to 15 s), ``aspect_ratio``, ``resolution`` and optional ``image`` /
  ``reference_images``; returns ``{"request_id": ...}``
- ``GET {base}/videos/{request_id}`` until ``status`` is ``done`` or ``failed``;
  a done job carries ``video.url`` (temporary, so it is downloaded at once),
  ``video.duration``, ``video.respect_moderation`` and ``usage.cost_in_usd_ticks``

The base URL and model are configurable (``STUDIO_XAI_BASE_URL``,
``STUDIO_XAI_VIDEO_MODEL``) because both have moved before.
"""

from __future__ import annotations

import asyncio
import math
import os
from collections.abc import Callable
from typing import Any, Final

import httpx

from ..media_providers import (
    MediaKind,
    MediaRequest,
    MediaResult,
    ProviderCharged,
    ProviderError,
    ProviderNotCharged,
    ProviderRefusal,
    order_accepted,
)
from .ordering import error_for, send_order
from .polling import patient_get

PROVIDER: Final[str] = "xai"
# The docs moved from api.x.ai to api.grok.com in 2026; override if that changes again.
DEFAULT_BASE_URL: Final[str] = "https://api.grok.com/v1"
DEFAULT_VIDEO_MODEL: Final[str] = "grok-imagine-video-1.5"
MIN_SECONDS: Final[int] = 1
MAX_SECONDS: Final[int] = 15
ASPECTS: Final[frozenset[str]] = frozenset(
    {"1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9", "5:2"}
)
RESOLUTIONS: Final[frozenset[str]] = frozenset({"480p", "720p", "1080p"})
DEFAULT_RESOLUTION: Final[str] = "1080p"
# Grok Imagine makes 1080p from text only; with reference images it stops at 720p.
REFERENCE_RESOLUTION: Final[str] = "720p"
MAX_REFERENCE_IMAGES: Final[int] = 3
USD_TICKS: Final[int] = 10_000_000_000  # xAI bills in ticks: 1 USD = 1e10 ticks
POLL_SECONDS: Final[float] = 5.0
MAX_POLLS: Final[int] = 120  # ten minutes at the default interval
HTTP_TIMEOUT: Final[float] = 120.0

_REFUSAL_CODES: Final[frozenset[str]] = frozenset({"permission_denied"})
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
    return (os.getenv("STUDIO_XAI_BASE_URL", "").strip() or DEFAULT_BASE_URL).rstrip("/")


def video_model() -> str:
    return os.getenv("STUDIO_XAI_VIDEO_MODEL", "").strip() or DEFAULT_VIDEO_MODEL


def clip_seconds(seconds: float | None) -> int:
    """Whole seconds from 1 to 15, rounded up so a shot is never short."""
    wanted = math.ceil(float(seconds or 8))
    return max(MIN_SECONDS, min(MAX_SECONDS, wanted))


def _looks_like_refusal(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in _REFUSAL_WORDS)


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True)


def _data_url(image: dict[str, Any]) -> str | None:
    """A stored reference image (Gemini's inline shape) as a data URL for xAI."""
    data = image.get("bytesBase64Encoded")
    if not data:
        return None
    mime = str(image.get("mimeType") or "image/png")
    return f"data:{mime};base64,{data}"


def _reference_urls(request: MediaRequest) -> list[str]:
    return [
        url
        for image in request.options.get("reference_images", [])
        if isinstance(image, dict) and (url := _data_url(image))
    ][:MAX_REFERENCE_IMAGES]


def _resolution(request: MediaRequest) -> str:
    """The size to ask for: 1080p unless the request says less or carries references."""
    wanted = str(request.options.get("resolution") or DEFAULT_RESOLUTION)
    if wanted not in RESOLUTIONS:
        wanted = DEFAULT_RESOLUTION
    if wanted == "1080p" and _reference_urls(request):
        return REFERENCE_RESOLUTION
    return wanted


def _billed_usd(job: dict[str, Any]) -> float | None:
    """What xAI says the job cost, or None when it does not say."""
    ticks = (job.get("usage") or {}).get("cost_in_usd_ticks")
    if isinstance(ticks, int | float) and ticks >= 0:
        return round(float(ticks) / USD_TICKS, 4)
    return None


class XaiVideoProvider:
    """Grok Imagine text-to-video, with up to three reference images."""

    name = PROVIDER
    kinds = frozenset({MediaKind.VIDEO})

    def __init__(
        self,
        *,
        api_key: str,
        video_per_second: float,
        video_720p_per_second: float | None = None,
        client_factory: ClientFactory | None = None,
        poll_seconds: float = POLL_SECONDS,
        max_polls: int = MAX_POLLS,
    ) -> None:
        if not api_key:
            raise ValueError("an xAI API key is required")
        self.model = video_model()
        self._key = api_key
        self._per_second = max(0.0, float(video_per_second))
        lower = video_per_second if video_720p_per_second is None else video_720p_per_second
        self._per_second_720p = max(0.0, float(lower))
        self._client_factory = client_factory or _default_client
        self._poll_seconds = poll_seconds
        self._max_polls = max_polls

    def estimate_cost(self, request: MediaRequest) -> float:
        rate = self._per_second if _resolution(request) == "1080p" else self._per_second_720p
        return round(clip_seconds(request.duration_s) * rate, 4)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        text = response.text[:500]
        if response.status_code in {400, 403} and _looks_like_refusal(text):
            raise ProviderRefusal(text)
        raise error_for(response.status_code, f"xAI answered {response.status_code}: {text}")

    def _body(self, request: MediaRequest) -> dict[str, Any]:
        aspect = request.aspect_ratio if request.aspect_ratio in ASPECTS else "16:9"
        body: dict[str, Any] = {
            "model": self.model,
            "prompt": request.prompt,
            "duration": clip_seconds(request.duration_s),
            "aspect_ratio": aspect,
            "resolution": _resolution(request),
        }
        refs = _reference_urls(request)
        if refs:
            body["reference_images"] = [{"url": url} for url in refs]
        return body

    async def generate(self, request: MediaRequest) -> MediaResult:
        if request.kind is not MediaKind.VIDEO:
            raise ValueError("this adapter generates video")
        body = self._body(request)
        async with self._client_factory() as client:
            charged = self.estimate_cost(request)
            started = await send_order(
                client,
                f"{base_url()}/videos/generations",
                provider=self.name,
                label="xAI",
                price=charged,
                json=body,
                headers=self._headers(),
            )
            self._raise_for(started)
            request_id = (started.json() or {}).get("request_id")
            if not request_id:
                raise ProviderError("xAI did not return a request id")
            await order_accepted(request_id)
            job = await self._wait(client, str(request_id), charged)
            billed = _billed_usd(job)
            cost = charged if billed is None else billed
            video = job.get("video") or {}
            if video.get("respect_moderation") is False or not video.get("url"):
                # The clip was made before it was withheld, so it counts.
                raise ProviderRefusal("xAI moderation withheld the video", cost_usd=cost)
            try:
                download = await patient_get(client, str(video["url"]), pause_s=self._poll_seconds)
            except httpx.HTTPError as exc:
                raise ProviderCharged(f"xAI download failed: {exc}", cost_usd=cost) from exc
            if download.status_code >= 400:
                raise ProviderCharged(
                    f"xAI download answered {download.status_code}", cost_usd=cost
                )
        duration = float(video.get("duration") or body["duration"])
        return MediaResult(
            kind=MediaKind.VIDEO,
            provider=self.name,
            model=str(job.get("model") or self.model),
            asset_uri="",
            duration_s=duration,
            cost_usd=cost,
            metadata={
                "request_id": str(request_id),
                "aspect_ratio": body["aspect_ratio"],
                "resolution": body["resolution"],
                "duration_s": duration,
                "billed_by_provider": billed is not None,
            },
            content=download.content,
            mime_type="video/mp4",
        )

    async def _wait(
        self, client: httpx.AsyncClient, request_id: str, charged: float
    ) -> dict[str, Any]:
        """Poll the job. Once it was accepted, losing track of it counts as charged."""
        for _ in range(self._max_polls):
            try:
                polled = await patient_get(
                    client,
                    f"{base_url()}/videos/{request_id}",
                    pause_s=self._poll_seconds,
                    headers=self._headers(),
                )
            except httpx.HTTPError as exc:
                raise ProviderCharged(f"xAI poll failed: {exc}", cost_usd=charged) from exc
            try:
                self._raise_for(polled)
            except ProviderRefusal:
                raise
            except ProviderError as exc:
                raise ProviderCharged(str(exc), cost_usd=charged) from exc
            job = polled.json() or {}
            status = str(job.get("status") or "")
            if status == "done":
                return job
            if status == "failed":
                error = job.get("error") or {}
                message = str(error.get("message") or error or "the job failed")
                if str(error.get("code") or "") in _REFUSAL_CODES or _looks_like_refusal(message):
                    raise ProviderRefusal(message, cost_usd=_billed_usd(job) or 0.0)
                if _billed_usd(job) == 0:
                    raise ProviderNotCharged(message)
                raise ProviderError(message)
            await asyncio.sleep(self._poll_seconds)
        raise ProviderCharged(f"xAI job {request_id} did not finish in time", cost_usd=charged)
