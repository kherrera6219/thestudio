"""Gemini API media adapters: Imagen (image), Veo (video), Gemini TTS (voice), Lyria (music).

These are the studio's first real providers (build-out PR 5). Each adapter takes
the API key per call, so keys arrive from the vault for one request and are
never stored. The HTTP transport is injectable for tests.

Endpoints follow the Gemini API documentation as of 2026-12-20:

- Imagen: ``POST /v1beta/models/{model}:predict``
- Veo: ``POST /v1beta/models/{model}:predictLongRunning``, poll the operation,
  then download ``response.generateVideoResponse.generatedSamples[0].video.uri``
- TTS: ``POST /v1beta/models/{model}:generateContent`` with an AUDIO modality;
  returns 24 kHz 16-bit mono PCM, wrapped here as WAV
- Lyria: ``POST /v1beta/interactions``; audio arrives as base64 in a
  ``model_output`` step

Model ids are configurable (``STUDIO_GEMINI_*_MODEL``) because preview ids change.
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
import wave
from collections.abc import Callable
from typing import Any, Final

import httpx

from ..cost import Rates
from ..media_providers import (
    MediaKind,
    MediaRequest,
    MediaResult,
    ProviderCharged,
    ProviderError,
    ProviderRefusal,
)

BASE_URL: Final[str] = "https://generativelanguage.googleapis.com/v1beta"
PROVIDER: Final[str] = "gemini"

DEFAULT_MODELS: Final[dict[MediaKind, str]] = {
    MediaKind.IMAGE: "imagen-4.0-generate-001",
    MediaKind.VIDEO: "veo-3.1-fast-generate-preview",
    MediaKind.VOICE: "gemini-2.5-flash-preview-tts",
    MediaKind.MUSIC: "lyria-3.5",
}
_MODEL_ENV: Final[dict[MediaKind, str]] = {
    MediaKind.IMAGE: "STUDIO_GEMINI_IMAGE_MODEL",
    MediaKind.VIDEO: "STUDIO_GEMINI_VIDEO_MODEL",
    MediaKind.VOICE: "STUDIO_GEMINI_VOICE_MODEL",
    MediaKind.MUSIC: "STUDIO_GEMINI_MUSIC_MODEL",
}

VEO_DURATIONS: Final[tuple[int, ...]] = (4, 6, 8)
VEO_ASPECTS: Final[frozenset[str]] = frozenset({"16:9", "9:16"})
IMAGEN_ASPECTS: Final[frozenset[str]] = frozenset({"1:1", "3:4", "4:3", "9:16", "16:9"})
TTS_SAMPLE_RATE: Final[int] = 24000
DEFAULT_VOICE: Final[str] = "Kore"
POLL_SECONDS: Final[float] = 10.0
MAX_POLLS: Final[int] = 60  # ten minutes at the default interval
HTTP_TIMEOUT: Final[float] = 120.0

_REFUSAL_WORDS: Final[tuple[str, ...]] = (
    "safety",
    "blocked",
    "policy",
    "prohibited",
    "responsible ai",
    "filtered",
    "raimediafiltered",
    "not allowed",
    "violat",
)


def model_for(kind: MediaKind) -> str:
    """The configured Gemini model id for a media kind."""
    return os.getenv(_MODEL_ENV[kind], "").strip() or DEFAULT_MODELS[kind]


def _looks_like_refusal(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in _REFUSAL_WORDS)


def _veo_duration(seconds: float | None) -> int:
    """Veo accepts 4, 6 or 8 seconds; round up to the next allowed length."""
    wanted = float(seconds or 8)
    for allowed in VEO_DURATIONS:
        if wanted <= allowed:
            return allowed
    return VEO_DURATIONS[-1]


def _reference_images(request: MediaRequest) -> list[dict[str, Any]]:
    return [r for r in (request.options or {}).get("reference_images", []) if isinstance(r, dict)]


def video_seconds(request: MediaRequest) -> int:
    """The clip length Veo will bill: 8 s whenever reference images are sent."""
    if _reference_images(request):
        return VEO_DURATIONS[-1]
    return _veo_duration(request.duration_s)


def pcm_to_wav(pcm: bytes, sample_rate: int = TTS_SAMPLE_RATE) -> bytes:
    """Wrap raw 16-bit mono PCM in a WAV container."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


ClientFactory = Callable[[], httpx.AsyncClient]


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True)


class GeminiMediaProvider:
    """One Gemini adapter per media kind; the call shape differs per kind."""

    name = PROVIDER

    def __init__(
        self,
        kind: MediaKind,
        *,
        api_key: str,
        rates: Rates,
        client_factory: ClientFactory | None = None,
        poll_seconds: float = POLL_SECONDS,
        max_polls: int = MAX_POLLS,
    ) -> None:
        if kind not in DEFAULT_MODELS:
            raise ValueError(f"Gemini has no {kind.value} adapter")
        if not api_key:
            raise ValueError("a Gemini API key is required")
        self.kind = kind
        self.kinds = frozenset({kind})
        self.model = model_for(kind)
        self._key = api_key
        self._rates = rates
        self._client_factory = client_factory or _default_client
        self._poll_seconds = poll_seconds
        self._max_polls = max_polls

    # -- cost ---------------------------------------------------------------

    def estimate_cost(self, request: MediaRequest) -> float:
        if self.kind is MediaKind.IMAGE:
            return round(self._rates.image_per_item, 4)
        if self.kind is MediaKind.VIDEO:
            return round(video_seconds(request) * self._rates.video_per_second, 4)
        seconds = float(request.duration_s or 0)
        if self.kind is MediaKind.VOICE:
            return round(seconds * self._rates.voice_per_second, 4)
        return round(seconds * self._rates.music_per_second, 4)

    # -- http ---------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._key, "Content-Type": "application/json"}

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        text = response.text[:500]
        if response.status_code == 400 and _looks_like_refusal(text):
            raise ProviderRefusal(text)
        raise ProviderError(f"Gemini answered {response.status_code}: {text}")

    async def _post(self, client: httpx.AsyncClient, url: str, body: dict[str, Any]) -> Any:
        try:
            response = await client.post(url, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise ProviderError(f"Gemini request failed: {exc}") from exc
        self._raise_for(response)
        return response.json()

    # -- generate -----------------------------------------------------------

    async def generate(self, request: MediaRequest) -> MediaResult:
        if request.kind is not self.kind:
            raise ValueError(f"this adapter generates {self.kind.value}")
        async with self._client_factory() as client:
            if self.kind is MediaKind.IMAGE:
                content, mime, meta = await self._image(client, request)
                duration = None
            elif self.kind is MediaKind.VIDEO:
                content, mime, meta = await self._video(client, request)
                duration = float(video_seconds(request))
            elif self.kind is MediaKind.VOICE:
                content, mime, meta = await self._voice(client, request)
                duration = meta.get("duration_s")
            else:
                content, mime, meta = await self._music(client, request)
                duration = request.duration_s
        return MediaResult(
            kind=self.kind,
            provider=self.name,
            model=self.model,
            asset_uri="",
            duration_s=duration,
            cost_usd=self.estimate_cost(request),
            metadata=meta,
            content=content,
            mime_type=mime,
        )

    async def _image(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        aspect = request.aspect_ratio if request.aspect_ratio in IMAGEN_ASPECTS else "16:9"
        body = {
            "instances": [{"prompt": request.prompt}],
            "parameters": {"sampleCount": 1, "aspectRatio": aspect},
        }
        data = await self._post(client, f"{BASE_URL}/models/{self.model}:predict", body)
        predictions = data.get("predictions") if isinstance(data, dict) else None
        if not predictions:
            raise ProviderRefusal("Imagen returned no image (likely filtered)")
        first = predictions[0]
        encoded = first.get("bytesBase64Encoded")
        if not encoded:
            reason = str(first.get("raiFilteredReason") or "no image data")
            raise ProviderRefusal(reason)
        return (
            base64.b64decode(encoded),
            str(first.get("mimeType") or "image/png"),
            {"aspect_ratio": aspect},
        )

    async def _video(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        aspect = request.aspect_ratio if request.aspect_ratio in VEO_ASPECTS else "16:9"
        seconds = video_seconds(request)
        resolution = str(request.options.get("resolution") or "720p")
        if seconds != 8 and resolution != "720p":
            resolution = "720p"  # 1080p and 4k need 8 s clips
        instance: dict[str, Any] = {"prompt": request.prompt}
        refs = _reference_images(request)
        if refs:
            instance["referenceImages"] = [{"image": r, "referenceType": "asset"} for r in refs[:3]]
        body = {
            "instances": [instance],
            "parameters": {
                "aspectRatio": aspect,
                "durationSeconds": str(seconds),
                "resolution": resolution,
                "personGeneration": "allow_adult" if refs else "allow_all",
            },
        }
        started = await self._post(
            client, f"{BASE_URL}/models/{self.model}:predictLongRunning", body
        )
        name = started.get("name") if isinstance(started, dict) else None
        if not name:
            raise ProviderError("Veo did not return an operation name")
        # From here on Google has the job and may bill it, whatever happens next.
        charged = self.estimate_cost(request)
        operation: dict[str, Any] = {}
        for _ in range(self._max_polls):
            try:
                polled = await client.get(f"{BASE_URL}/{name}", headers=self._headers())
            except httpx.HTTPError as exc:
                raise ProviderCharged(f"Veo poll failed: {exc}", cost_usd=charged) from exc
            try:
                self._raise_for(polled)
            except ProviderRefusal:
                raise
            except ProviderError as exc:
                raise ProviderCharged(str(exc), cost_usd=charged) from exc
            operation = polled.json()
            if operation.get("done"):
                break
            await asyncio.sleep(self._poll_seconds)
        else:
            raise ProviderCharged(f"Veo job {name} did not finish in time", cost_usd=charged)
        if operation.get("error"):
            message = str(operation["error"].get("message") or operation["error"])
            if _looks_like_refusal(message):
                raise ProviderRefusal(message)
            raise ProviderError(message)
        video_response = (operation.get("response") or {}).get("generateVideoResponse") or {}
        samples = video_response.get("generatedSamples") or []
        if not samples:
            reasons = video_response.get("raiMediaFilteredReasons") or ["no video returned"]
            raise ProviderRefusal("; ".join(str(r) for r in reasons))
        uri = (samples[0].get("video") or {}).get("uri")
        if not uri:
            raise ProviderError("Veo returned a sample without a video uri")
        try:
            download = await client.get(uri, headers={"x-goog-api-key": self._key})
        except httpx.HTTPError as exc:
            raise ProviderCharged(f"Veo download failed: {exc}", cost_usd=charged) from exc
        if download.status_code >= 400:
            raise ProviderCharged(f"Veo download answered {download.status_code}", cost_usd=charged)
        return (
            download.content,
            "video/mp4",
            {
                "operation": name,
                "aspect_ratio": aspect,
                "resolution": resolution,
                "duration_s": seconds,
            },
        )

    async def _voice(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        voice = str(request.options.get("voice") or DEFAULT_VOICE)
        body = {
            "contents": [{"parts": [{"text": request.prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
            },
        }
        data = await self._post(client, f"{BASE_URL}/models/{self.model}:generateContent", body)
        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not candidates:
            feedback = (data or {}).get("promptFeedback") if isinstance(data, dict) else None
            raise ProviderRefusal(f"TTS returned no audio: {feedback}")
        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        inline = next((p.get("inlineData") for p in parts if p.get("inlineData")), None)
        if not inline or not inline.get("data"):
            reason = candidates[0].get("finishReason") or "no audio data"
            raise ProviderRefusal(str(reason))
        pcm = base64.b64decode(inline["data"])
        duration = round(len(pcm) / (2 * TTS_SAMPLE_RATE), 3)
        return pcm_to_wav(pcm), "audio/wav", {"voice": voice, "duration_s": duration}

    async def _music(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        prompt = request.prompt
        if request.duration_s:
            prompt = f"{prompt}\nLength: about {round(request.duration_s)} seconds. Instrumental."
        body: dict[str, Any] = {"model": self.model, "input": prompt}
        if self.model.startswith("lyria-3.5"):
            body["response_format"] = {"type": "audio"}
        data = await self._post(client, f"{BASE_URL}/interactions", body)
        steps = data.get("steps") if isinstance(data, dict) else None
        for step in steps or []:
            if step.get("type") != "model_output":
                continue
            for block in step.get("content") or []:
                if block.get("type") == "audio" and block.get("data"):
                    mime = str(
                        block.get("mime_type")
                        or block.get("mimeType")
                        or ("audio/wav" if "response_format" in body else "audio/mpeg")
                    )
                    return base64.b64decode(block["data"]), mime, {"prompt_length": len(prompt)}
        raise ProviderRefusal("Lyria returned no audio")


def gemini_registry(
    api_key: str,
    rates: Rates,
    *,
    client_factory: ClientFactory | None = None,
    poll_seconds: float = POLL_SECONDS,
):
    """A registry with Gemini bound to image, video, voice and music."""
    from ..media_providers import MediaProviderRegistry

    registry = MediaProviderRegistry()
    for kind in DEFAULT_MODELS:
        registry.register(
            GeminiMediaProvider(
                kind,
                api_key=api_key,
                rates=rates,
                client_factory=client_factory,
                poll_seconds=poll_seconds,
            )
        )
    return registry
