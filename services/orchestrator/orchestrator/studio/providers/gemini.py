"""Gemini API media adapters: Nano Banana (image), Omni (video), Gemini TTS (voice), Lyria (music).

These are the studio's first real providers (build-out PR 5). Each adapter takes
the API key per call, so keys arrive from the vault for one request and are
never stored. The HTTP transport is injectable for tests.

Every kind uses the Interactions API (``POST /v1beta/interactions``), checked against
the Gemini API documentation on 2026-12-25. The request names a ``response_format``; the
media comes back in a ``model_output`` step, as base64 ``data`` or, for video, as the
``uri`` of a file to wait for and download. ``store`` is false, so Google does not keep
the request for later turns, except for video: Google only hands out a ``uri`` for a stored
request (first seen 2026-12-28), so a clip's request is deleted once the clip is here.

Model ids are configurable (``STUDIO_GEMINI_*_MODEL``). ``RETIRED_MODELS`` lists the ones
Google has shut down, so an old setting is reported instead of failing shot by shot.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
import wave
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Final

import httpx

from shared_runtime import config, http_pool

from ..cost import Rates, billed_clip_seconds
from ..media_providers import (
    EDIT_VIDEO,
    PREVIOUS_FRAME,
    MediaKind,
    MediaProviderRegistry,
    MediaRequest,
    MediaResult,
    ProviderCharged,
    ProviderError,
    ProviderRefusal,
    order_accepted,
)
from . import gemini_files
from .ordering import error_for, send_order
from .polling import patient_get

LOGGER = logging.getLogger(__name__)

BASE_URL: Final[str] = "https://generativelanguage.googleapis.com/v1beta"
PROVIDER: Final[str] = "gemini"

DEFAULT_MODELS: Final[dict[MediaKind, str]] = {
    MediaKind.IMAGE: "gemini-nano-banana-2.1",
    MediaKind.VIDEO: "gemini-omni-1.2-flash",
    MediaKind.VOICE: "gemini-3.8-flash-tts",
    MediaKind.MUSIC: "lyria-3.5",
}
MODEL_ENV: Final[dict[MediaKind, str]] = {
    MediaKind.IMAGE: "STUDIO_GEMINI_IMAGE_MODEL",
    MediaKind.VIDEO: "STUDIO_GEMINI_VIDEO_MODEL",
    MediaKind.VOICE: "STUDIO_GEMINI_VOICE_MODEL",
    MediaKind.MUSIC: "STUDIO_GEMINI_MUSIC_MODEL",
}
# Model id prefix -> the day Google shut it down (Gemini API deprecations page).
RETIRED_MODELS: Final[dict[str, date]] = {
    "imagen-4.0": date(2026, 8, 17),
    "veo-3.1": date(2026, 10, 22),
    "gemini-2.5-flash-preview-tts": date(2026, 11, 17),
    "gemini-2.5-pro-preview-tts": date(2026, 11, 17),
}

VIDEO_ASPECTS: Final[frozenset[str]] = frozenset({"16:9", "9:16"})
IMAGE_ASPECTS: Final[frozenset[str]] = frozenset({"1:1", "3:4", "4:3", "9:16", "16:9"})
IMAGE_SIZE: Final[str] = "1K"
DEFAULT_RESOLUTION: Final[str] = "1080p"
# What a second costs next to 1080p, from the output tokens Google bills per second
# (5,792 at 720p, 8,688 at 1080p, 17,376 at 4K).
RESOLUTION_COST: Final[dict[str, float]] = {"720p": 5792 / 8688, "1080p": 1.0, "4k": 2.0}
MAX_REFERENCE_IMAGES: Final[int] = 6
TTS_SAMPLE_RATE: Final[int] = 24000
DEFAULT_VOICE: Final[str] = "Kore"
POLL_SECONDS: Final[float] = 5.0
MAX_POLLS: Final[int] = 120  # ten minutes at the default interval
# The call stays open while the model works, which takes minutes for a video.
HTTP_TIMEOUT: Final[httpx.Timeout] = httpx.Timeout(600.0, connect=30.0)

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
    return config.text(MODEL_ENV[kind])


def _looks_like_refusal(text: str) -> bool:
    lowered = text.lower()
    return any(word in lowered for word in _REFUSAL_WORDS)


def _said(response: httpx.Response) -> str:
    """The message in an error answer, or the start of the answer when it holds none."""
    try:
        message = response.json()["error"]["message"]
    except ValueError, KeyError, TypeError, IndexError:
        message = ""
    return str(message or response.text)[:500]


def retired_on(model: str, today: date | None = None) -> date | None:
    """The day Google shut ``model`` down, or None while it still answers."""
    now = today or datetime.now(UTC).date()
    for prefix, day in RETIRED_MODELS.items():
        if model.startswith(prefix) and day <= now:
            return day
    return None


def retired_message(kind: MediaKind, model: str) -> str:
    """What to do about a retired model setting, or an empty string."""
    day = retired_on(model)
    if day is None:
        return ""
    return (
        f"Google shut down {model} on {day.isoformat()}. "
        f"Remove {MODEL_ENV[kind]} to use {DEFAULT_MODELS[kind]}."
    )


def model_warnings() -> list[str]:
    """One line per media kind whose configured model no longer exists."""
    return [text for kind in DEFAULT_MODELS if (text := retired_message(kind, model_for(kind)))]


def _reference_images(request: MediaRequest) -> list[dict[str, Any]]:
    images = [r for r in request.options.get("reference_images", []) if isinstance(r, dict)]
    return images[:MAX_REFERENCE_IMAGES]


def _image_parts(images: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "image",
            "mime_type": str(image.get("mimeType") or "image/png"),
            "data": image.get("bytesBase64Encoded"),
        }
        for image in images
    ]


def _shown_from(request: MediaRequest) -> list[dict[str, Any]]:
    """The pictures of a shot. How the shot before it ended shows the place better than the
    plate made before anything was filmed, so it takes the plate's seat."""
    images = _reference_images(request)
    before = request.options.get(PREVIOUS_FRAME)
    if not isinstance(before, dict):
        return images
    kept = [i for i in images if not str(i.get("subject") or "").startswith("location:")]
    return [*kept[: MAX_REFERENCE_IMAGES - 1], {**before, "subject": PREVIOUS_FRAME}]


def _what_it_shows(image: dict[str, Any]) -> str:
    subject = str(image.get("subject") or "")
    if subject == PREVIOUS_FRAME:
        return (
            "is the last picture of the shot before this one. This shot goes on from there: "
            "the same light and place, everyone on the same side and of the same size. It is a "
            "new shot with its own framing, and the characters look as in their own pictures"
        )
    kind, _, name = subject.partition(":")
    name = str(image.get("name") or name)
    if not name:
        return "shows a character or place in this shot"
    about = f" ({image['about']})" if image.get("about") else ""
    return f"shows only the {kind} {name}{about}"


def _with_reference_tags(prompt: str, images: list[dict[str, Any]]) -> str:
    """The video prompt, with each picture's tag at the name it belongs to and a line on what
    it shows; Omni counts references from 0."""
    if not images:
        return prompt
    notes = []
    for index, image in enumerate(images):
        tag = f"<IMAGE_REF_{index}>"
        notes.append(f"{tag} {_what_it_shows(image)}.")
        if name := str(image.get("name") or ""):
            named = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
            prompt = named.sub(rf"\g<0> {tag}", prompt, count=1)
    cast = [i for i in images if str(i.get("subject") or "").startswith("character:")]
    if len(cast) > 1:
        notes.append(
            "These are different characters: never give one the colors, clothes or marks of "
            "another."
        )
    return f"{prompt}\n\n{' '.join(notes)} Keep them looking the same. Do not show the pictures."


def video_seconds(request: MediaRequest) -> int:
    """The clip length Omni makes and bills: whole seconds, 3 to 15."""
    return int(billed_clip_seconds(request.duration_s or 8))


def video_resolution(request: MediaRequest) -> str:
    wanted = str(request.options.get("resolution") or DEFAULT_RESOLUTION).lower()
    return wanted if wanted in RESOLUTION_COST else DEFAULT_RESOLUTION


def pcm_to_wav(pcm: bytes, sample_rate: int = TTS_SAMPLE_RATE) -> bytes:
    """Wrap raw 16-bit mono PCM in a WAV container."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def wav_seconds(data: bytes) -> float:
    """How long a WAV runs. The byte count wins over a header that overstates it."""
    with wave.open(io.BytesIO(data), "rb") as wav:
        width = wav.getsampwidth() * wav.getnchannels()
        frames = min(wav.getnframes(), len(data) // width)
        return round(frames / wav.getframerate(), 3)


ClientFactory = Callable[[], httpx.AsyncClient]


def _default_client() -> httpx.AsyncClient:
    connections = http_pool.shared("gemini-media")
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=connections, follow_redirects=True)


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
            return round(
                video_seconds(request)
                * self._rates.video_per_second
                * RESOLUTION_COST[video_resolution(request)],
                4,
            )
        seconds = float(request.duration_s or 0)
        if self.kind is MediaKind.VOICE:
            return round(seconds * self._rates.voice_per_second, 4)
        return round(self._rates.music_per_item + seconds * self._rates.music_per_second, 4)

    # -- http ---------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._key, "Content-Type": "application/json"}

    def _raise_for(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        text = response.text[:500]
        if response.status_code == 400 and _looks_like_refusal(text):
            raise ProviderRefusal(text)
        if response.status_code == 404:
            raise error_for(
                response,
                f"Google does not offer {self.model} (404). Check {MODEL_ENV[self.kind]}: "
                f"{_said(response)}",
            )
        raise error_for(response, f"Gemini answered {response.status_code}: {_said(response)}")

    async def _interact(
        self, client: httpx.AsyncClient, request: MediaRequest, body: dict[str, Any]
    ) -> dict[str, Any]:
        """One Interactions call. Returns the media block of the answer, with the call's id."""
        response = await send_order(
            client,
            f"{BASE_URL}/interactions",
            provider=self.name,
            label="Gemini",
            price=self.estimate_cost(request),
            json={"model": self.model, "store": False, **body},
            headers=self._headers(),
        )
        self._raise_for(response)
        data = response.json()
        # The answer comes when the work is done, so this id only helps to trace the bill.
        order_id = data.get("id") if isinstance(data, dict) else None
        await order_accepted(order_id)
        return {**self._media_block(data), "interaction_id": order_id}

    def _media_block(self, data: Any) -> dict[str, Any]:
        data = data if isinstance(data, dict) else {}
        wanted = {MediaKind.IMAGE: "image", MediaKind.VIDEO: "video"}.get(self.kind, "audio")
        said: list[str] = []
        found: dict[str, Any] | None = None
        for step in data.get("steps") or []:
            if step.get("type") != "model_output":
                continue
            for block in step.get("content") or []:
                if block.get("type") == wanted and (block.get("data") or block.get("uri")):
                    found = block  # the last one is the finished version
                elif block.get("text"):
                    said.append(str(block["text"]))
        if found is not None:
            return found
        error = data.get("error")
        if error:
            message = str(error.get("message") if isinstance(error, dict) else error)
            if not _looks_like_refusal(message):
                raise ProviderError(message)
            raise ProviderRefusal(message)
        # An answer without media is how the models decline a prompt.
        raise ProviderRefusal(" ".join(said)[:500] or f"{self.model} returned no {wanted}")

    # -- generate -----------------------------------------------------------

    async def generate(self, request: MediaRequest) -> MediaResult:
        if request.kind is not self.kind:
            raise ValueError(f"this adapter generates {self.kind.value}")
        if retired := retired_message(self.kind, self.model):
            raise ProviderError(retired)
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
        aspect = request.aspect_ratio if request.aspect_ratio in IMAGE_ASPECTS else "16:9"
        images = _reference_images(request)
        block = await self._interact(
            client,
            request,
            {
                "input": [{"type": "text", "text": request.prompt}, *_image_parts(images)],
                "response_format": {
                    "type": "image",
                    "mime_type": "image/jpeg",
                    "aspect_ratio": aspect,
                    "image_size": IMAGE_SIZE,
                },
            },
        )
        return (
            base64.b64decode(block["data"]),
            str(block.get("mime_type") or "image/jpeg"),
            {"aspect_ratio": aspect, "image_size": IMAGE_SIZE, "references": len(images)},
        )

    async def _video(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        if request.options.get(EDIT_VIDEO):
            return await self._changed_video(client, request)
        aspect = request.aspect_ratio if request.aspect_ratio in VIDEO_ASPECTS else "16:9"
        seconds = video_seconds(request)
        resolution = video_resolution(request)
        images = _shown_from(request)
        text = _with_reference_tags(request.prompt, images)
        body: dict[str, Any] = {
            # Google refuses ``delivery: uri`` without it.
            "store": True,
            "input": [*_image_parts(images), {"type": "text", "text": text}],
            "response_format": {
                "type": "video",
                "duration": f"{seconds}s",
                "aspect_ratio": aspect,
                "resolution": resolution,
                # A 1080p clip is too large to come back inside the answer.
                "delivery": "uri",
            },
        }
        if images:
            # Without this the first picture could be taken as the clip's first frame.
            body["generation_config"] = {"video_config": {"task": "reference_to_video"}}
        content = await self._clip(client, request, body)
        return (
            content,
            "video/mp4",
            {
                "aspect_ratio": aspect,
                "resolution": resolution,
                "duration_s": seconds,
                "references": len(images),
            },
        )

    async def _clip(
        self, client: httpx.AsyncClient, request: MediaRequest, body: dict[str, Any]
    ) -> bytes:
        """Order a clip, fetch it, and have Google delete the request."""
        block = await self._interact(client, request, body)
        content = (
            base64.b64decode(block["data"])
            if block.get("data")
            else await self._download(client, request, str(block["uri"]))
        )
        await self._forget(client, block["interaction_id"])
        return content

    async def _changed_video(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        """Change one clip of up to 10 seconds. Its length and shape stay as they are."""
        resolution = video_resolution(request)
        store = gemini_files.GeminiFiles(
            client, self._headers(), poll_seconds=self._poll_seconds, max_polls=self._max_polls
        )
        name = await store.upload(request.options[EDIT_VIDEO])
        try:
            body = {
                "store": True,
                "input": [
                    {"type": "video", "mime_type": "video/mp4", "uri": gemini_files.uri_of(name)},
                    {"type": "text", "text": request.prompt},
                ],
                "response_format": {"type": "video", "resolution": resolution, "delivery": "uri"},
                "generation_config": {"video_config": {"task": "edit"}},
            }
            content = await self._clip(client, request, body)
        finally:
            await store.delete(name)
        return content, "video/mp4", {"edited": True, "resolution": resolution}

    async def _forget(self, client: httpx.AsyncClient, interaction_id: Any) -> None:
        """Delete a stored request at Google. The clip is here, so a failure is only logged."""
        if not re.fullmatch(r"[A-Za-z0-9_-]+", str(interaction_id or "")):
            return
        try:
            answer = await client.delete(
                f"{BASE_URL}/interactions/{interaction_id}", headers=self._headers(), timeout=30.0
            )
            answer.raise_for_status()
        except httpx.HTTPError as exc:
            LOGGER.warning("Google still stores video request %s: %s", interaction_id, exc)

    async def _download(self, client: httpx.AsyncClient, request: MediaRequest, uri: str) -> bytes:
        """Wait for a finished clip's file and fetch it. The clip is already paid for."""
        charged = self.estimate_cost(request)
        # Only the file's name is taken from the answer, so the key goes to Google alone.
        name = re.search(r"files/([A-Za-z0-9_-]+)", uri)
        if name is None:
            raise ProviderCharged("Gemini returned a video without a file name", cost_usd=charged)
        url = f"{BASE_URL}/files/{name.group(1)}"
        try:
            for _ in range(self._max_polls):
                polled = await patient_get(
                    client, url, pause_s=self._poll_seconds, headers=self._headers()
                )
                polled.raise_for_status()
                state = str(polled.json().get("state") or "")
                if state == "ACTIVE":
                    break
                if state == "FAILED":
                    raise ProviderCharged("Gemini could not finish the video", cost_usd=charged)
                await asyncio.sleep(self._poll_seconds)
            else:
                raise ProviderCharged("the video file was not ready in time", cost_usd=charged)
            download = await patient_get(
                client,
                f"{url}:download",
                pause_s=self._poll_seconds,
                params={"alt": "media"},
                headers=self._headers(),
            )
            download.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderCharged(f"video download failed: {exc}", cost_usd=charged) from exc
        return download.content

    async def _voice(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        voice = str(request.options.get("voice") or DEFAULT_VOICE)
        # The model speaks ``text`` word for word; how to say it goes in the style.
        line: dict[str, Any] = {"type": "text", "text": request.prompt}
        delivery = str(request.options.get("delivery") or "").strip()
        if delivery:
            line["annotations"] = [{"type": "speech_metadata", "style": delivery}]
        block = await self._interact(
            client,
            request,
            {
                "input": [{"type": "user_input", "content": [line]}],
                "response_format": {"type": "audio", "mime_type": "audio/wav"},
                "generation_config": {"speech_config": [{"voice": voice}]},
            },
        )
        audio = base64.b64decode(block["data"])
        if not audio.startswith(b"RIFF"):
            audio = pcm_to_wav(audio)
        return audio, "audio/wav", {"voice": voice, "duration_s": wav_seconds(audio)}

    async def _music(
        self, client: httpx.AsyncClient, request: MediaRequest
    ) -> tuple[bytes, str, dict[str, Any]]:
        prompt = request.prompt
        if request.duration_s:
            prompt = f"{prompt}\nLength: about {round(request.duration_s)} seconds. Instrumental."
        block = await self._interact(
            client, request, {"input": prompt, "response_format": {"type": "audio"}}
        )
        mime = str(block.get("mime_type") or block.get("mimeType") or "audio/wav")
        return base64.b64decode(block["data"]), mime, {"prompt_length": len(prompt)}


def gemini_registry(
    api_key: str,
    rates: Rates,
    *,
    client_factory: ClientFactory | None = None,
    poll_seconds: float = POLL_SECONDS,
) -> MediaProviderRegistry:
    """A registry with Gemini bound to image, video, voice and music."""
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
