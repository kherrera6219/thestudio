"""Google's file store, for a clip that the video model should change.

A clip is too large to go inside the order. It is put in the store first, which is free, and
deleted there after the order; Google itself drops it after two days.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Final

import httpx

from ..media_providers import ProviderNotCharged

LOGGER = logging.getLogger(__name__)
HOST: Final[str] = "https://generativelanguage.googleapis.com"
UPLOAD_URL: Final[str] = f"{HOST}/upload/v1beta/files"


def uri_of(name: str) -> str:
    return f"{HOST}/v1beta/{name}"


class GeminiFiles:
    def __init__(
        self,
        client: httpx.AsyncClient,
        headers: dict[str, str],
        *,
        poll_seconds: float,
        max_polls: int,
    ) -> None:
        self._client = client
        self._headers = headers
        self._poll_seconds = poll_seconds
        self._max_polls = max_polls

    async def upload(self, clip: bytes) -> str:
        """Put a clip in Google's file store and wait for it. Nothing is ordered or billed yet."""
        try:
            started = await self._client.post(
                UPLOAD_URL,
                headers={
                    **self._headers,
                    "X-Goog-Upload-Protocol": "resumable",
                    "X-Goog-Upload-Command": "start",
                    "X-Goog-Upload-Header-Content-Length": str(len(clip)),
                    "X-Goog-Upload-Header-Content-Type": "video/mp4",
                },
                json={"file": {"display_name": "clip"}},
            )
            started.raise_for_status()
            target = httpx.URL(started.headers.get("x-goog-upload-url", ""))
            if target.scheme != "https" or not str(target.host).endswith(".googleapis.com"):
                raise ProviderNotCharged("Google gave no address for the clip")
            sent = await self._client.post(
                target,
                headers={"X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
                content=clip,
            )
            sent.raise_for_status()
            found = re.fullmatch(r"files/[A-Za-z0-9_-]+", str(sent.json()["file"]["name"]))
            if found is None:
                raise ProviderNotCharged("Google did not say where it put the clip")
            name = found.group(0)
            for _ in range(self._max_polls):
                state = await self._client.get(uri_of(name), headers=self._headers)
                state.raise_for_status()
                if (now := state.json().get("state")) == "ACTIVE":
                    return name
                if now == "FAILED":
                    break
                await asyncio.sleep(self._poll_seconds)
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ProviderNotCharged(f"the clip could not be sent to Google: {exc}") from exc
        await self.delete(name)
        raise ProviderNotCharged("Google could not read the clip")

    async def delete(self, name: str) -> None:
        """Delete an uploaded clip at Google, which would drop it after two days itself."""
        try:
            answer = await self._client.delete(uri_of(name), headers=self._headers, timeout=30.0)
            answer.raise_for_status()
        except httpx.HTTPError as exc:
            LOGGER.warning("Google still stores the clip %s: %s", name, exc)
