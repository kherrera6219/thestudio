"""ByteDance Seedance video adapter, through BytePlus ModelArk: the third video model.

Like the other adapters it takes the API key per call and never stores it. The HTTP
transport is injectable for tests.

Endpoints follow the ModelArk documentation as of 2026-12-28:

- ``POST {base}/contents/generations/tasks`` with ``model``, ``content`` (the prompt, then
  reference images with the role ``reference_image``), ``ratio``, ``duration``,
  ``resolution``, ``generate_audio`` and ``watermark``; returns ``{"id": ...}``
- ``GET {base}/contents/generations/tasks/{id}`` until ``status`` is ``succeeded`` or
  ``failed``; a finished task carries ``content.video_url`` (temporary, so it is downloaded at
  once) and ``usage.completion_tokens``, which is what BytePlus bills

No real order has been placed yet: only the mocked tests have run.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from typing import Any, Final
from urllib.parse import quote

import httpx

from shared_runtime import config, http_pool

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

PROVIDER: Final[str] = "seedance"
# What every Seedance model since 2.0 can film.
MIN_SECONDS: Final[int] = 4
MAX_SECONDS: Final[int] = 15
ASPECTS: Final[frozenset[str]] = frozenset({"16:9", "4:3", "1:1", "3:4", "9:16", "21:9"})
MAX_REFERENCE_IMAGES: Final[int] = 9
# 1080p costs two and a half times as much, and the cut is made in 1080p either way.
RESOLUTION: Final[str] = "720p"
# BytePlus bills tokens: width x height x frames / 1024. Every 720p shape has about as many
# pixels, and clips have 24 frames per second.
TOKENS_PER_SECOND: Final[float] = 930_000 * 24 / 1024
POLL_SECONDS: Final[float] = 5.0
MAX_POLLS: Final[int] = 240  # twenty minutes at the default interval
HTTP_TIMEOUT: Final[float] = 120.0

_ENDED_BADLY: Final[frozenset[str]] = frozenset({"failed", "expired", "cancelled"})
_REFUSAL_WORDS: Final[tuple[str, ...]] = (
    "sensitive",
    "policy",
    "copyright",
    "real person",
    "human face",
)

ClientFactory = Callable[[], httpx.AsyncClient]


def tasks_url() -> str:
    return config.text("STUDIO_SEEDANCE_BASE_URL").rstrip("/") + "/contents/generations/tasks"


def video_model() -> str:
    return config.text("STUDIO_SEEDANCE_VIDEO_MODEL")


def clip_seconds(seconds: float | None) -> int:
    """Whole seconds from 4 to 15, rounded up so a shot is never short."""
    return max(MIN_SECONDS, min(MAX_SECONDS, math.ceil(float(seconds or 8))))


def _looks_like_refusal(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in _REFUSAL_WORDS)


def _default_client() -> httpx.AsyncClient:
    connections = http_pool.shared("seedance-video")
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=connections, follow_redirects=True)


def _references(request: MediaRequest) -> list[dict[str, Any]]:
    """The stored reference images (Gemini's inline shape) as ModelArk takes them."""
    found = [
        {
            "type": "image_url",
            "role": "reference_image",
            "image_url": {
                "url": f"data:{image.get('mimeType') or 'image/png'};base64,"
                f"{image['bytesBase64Encoded']}"
            },
        }
        for image in request.options.get("reference_images", [])
        if isinstance(image, dict) and image.get("bytesBase64Encoded")
    ]
    return found[:MAX_REFERENCE_IMAGES]


class SeedanceVideoProvider:
    """Seedance text-to-video, with up to nine reference images."""

    name = PROVIDER
    kinds = frozenset({MediaKind.VIDEO})

    def __init__(
        self,
        *,
        api_key: str,
        per_million_tokens: float,
        client_factory: ClientFactory | None = None,
        poll_seconds: float = POLL_SECONDS,
        max_polls: int = MAX_POLLS,
    ) -> None:
        if not api_key:
            raise ValueError("a BytePlus API key is required")
        self.model = video_model()
        self._key = api_key
        self._per_token = max(0.0, float(per_million_tokens)) / 1_000_000
        self._client_factory = client_factory or _default_client
        self._poll_seconds = poll_seconds
        self._max_polls = max_polls

    def estimate_cost(self, request: MediaRequest) -> float:
        tokens = clip_seconds(request.duration_s) * TOKENS_PER_SECOND
        return round(tokens * self._per_token, 4)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}

    def _billed_usd(self, task: dict[str, Any]) -> float | None:
        """What the task's tokens cost, or None when BytePlus does not count them."""
        tokens = (task.get("usage") or {}).get("completion_tokens")
        if isinstance(tokens, int | float) and tokens >= 0:
            return round(float(tokens) * self._per_token, 4)
        return None

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        text = response.text[:500]
        if response.status_code in {400, 403} and _looks_like_refusal(text):
            raise ProviderRefusal(text)
        raise error_for(response, f"Seedance answered {response.status_code}: {text}")

    def _body(self, request: MediaRequest) -> dict[str, Any]:
        return {
            "model": self.model,
            "content": [{"type": "text", "text": request.prompt}, *_references(request)],
            "ratio": request.aspect_ratio if request.aspect_ratio in ASPECTS else "16:9",
            "duration": clip_seconds(request.duration_s),
            "resolution": RESOLUTION,
            "generate_audio": True,
            "watermark": False,
        }

    async def generate(self, request: MediaRequest) -> MediaResult:
        if request.kind is not MediaKind.VIDEO:
            raise ValueError("this adapter generates video")
        body = self._body(request)
        charged = self.estimate_cost(request)
        async with self._client_factory() as client:
            started = await send_order(
                client,
                tasks_url(),
                provider=self.name,
                label="Seedance",
                price=charged,
                json=body,
                headers=self._headers(),
            )
            self._raise_for(started)
            task_id = (started.json() or {}).get("id")
            if not task_id:
                raise ProviderError("Seedance did not return a task id")
            await order_accepted(str(task_id))
            task = await self._wait(client, str(task_id), charged)
            billed = self._billed_usd(task)
            cost = charged if billed is None else billed
            content = await self._download(client, task, cost)
        duration = float(task.get("duration") or body["duration"])
        return MediaResult(
            kind=MediaKind.VIDEO,
            provider=self.name,
            model=str(task.get("model") or self.model),
            asset_uri="",
            duration_s=duration,
            cost_usd=cost,
            metadata={
                "request_id": str(task_id),
                "aspect_ratio": body["ratio"],
                "resolution": body["resolution"],
                "duration_s": duration,
                "billed_by_provider": billed is not None,
            },
            content=content,
            mime_type="video/mp4",
        )

    async def _download(
        self, client: httpx.AsyncClient, task: dict[str, Any], cost: float
    ) -> bytes:
        url = str((task.get("content") or {}).get("video_url") or "")
        if not url:
            raise ProviderCharged("Seedance finished without a video", cost_usd=cost)
        try:
            answer = await patient_get(client, url, pause_s=self._poll_seconds)
        except httpx.HTTPError as exc:
            raise ProviderCharged(f"Seedance download failed: {exc}", cost_usd=cost) from exc
        if answer.status_code >= 400:
            raise ProviderCharged(f"Seedance download answered {answer.status_code}", cost_usd=cost)
        return answer.content

    async def _wait(
        self, client: httpx.AsyncClient, task_id: str, charged: float
    ) -> dict[str, Any]:
        """Poll the task. Once it was accepted, losing track of it counts as charged."""
        for _ in range(self._max_polls):
            try:
                polled = await patient_get(
                    client,
                    f"{tasks_url()}/{quote(task_id, safe='')}",
                    pause_s=self._poll_seconds,
                    headers=self._headers(),
                )
                self._raise_for(polled)
            except (httpx.HTTPError, ProviderError) as exc:
                raise ProviderCharged(f"Seedance poll failed: {exc}", cost_usd=charged) from exc
            task: dict[str, Any] = polled.json() or {}
            status = str(task.get("status") or "")
            if status == "succeeded":
                return task
            if status in _ENDED_BADLY:
                raise self._failure(task, status)
            await asyncio.sleep(self._poll_seconds)
        raise ProviderCharged(f"Seedance task {task_id} did not finish in time", cost_usd=charged)

    def _failure(self, task: dict[str, Any], status: str) -> ProviderError | ProviderRefusal:
        error = task.get("error") or {}
        text = f"{error.get('code') or status}: {error.get('message') or 'the task ended'}"
        billed = self._billed_usd(task)
        if _looks_like_refusal(text):
            return ProviderRefusal(text, cost_usd=billed or 0.0)
        return ProviderNotCharged(text) if billed == 0 else ProviderError(text)
