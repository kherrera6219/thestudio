"""render_client.py: how the orchestrator talks to the isolated render worker."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, Protocol, cast

from shared_runtime import config, http_pool

from . import own_calls, work_pools
from .http_outcomes import asked_wait_seconds

LOGGER = logging.getLogger(__name__)

RENDER_URL_ENV = "STUDIO_RENDER_URL"
RENDER_KEY_ENV = "RENDER_WORKER_API_KEY"

# How long a film waits while others are rendered. A long film takes up to half an hour.
MAX_TURN_WAIT_S = 4 * 3600.0
# The worker kills FFmpeg and clears the files within five seconds.
DELETE_TIMEOUT_S = 10.0


class RenderUnavailable(RuntimeError):
    """No render worker is configured, or it could not be reached."""

    api_code = "render_worker_unavailable"


class RenderFailed(RuntimeError):
    """The render worker refused or failed the job."""

    api_code = "render_failed"


class UnreadableMedia(RenderFailed):
    """The worker could not read a file it was given, so trying again won't help."""


class RenderClient(Protocol):
    async def render(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    async def keyframes(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class HttpRenderClient:
    """Posts jobs to the render worker over HTTP."""

    def __init__(
        self, base_url: str, *, api_key: str = "", timeout_s: float = 1900.0, transport: Any = None
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.transport = transport

    @asynccontextmanager
    async def _calling(self, what: str) -> AsyncIterator[tuple[Any, dict[str, str]]]:
        """A client for the worker, and the headers of each request to it."""
        import httpx

        key = {"x-api-key": self.api_key} if self.api_key else {}
        with own_calls.calling("render-worker", what, key) as headers:
            transport = self.transport or http_pool.shared("render-worker")
            async with httpx.AsyncClient(timeout=self.timeout_s, transport=transport) as client:
                yield client, headers

    async def version(self, timeout_s: float) -> str:
        """The version of a worker that is ready; ``RenderUnavailable`` when it is not."""
        import httpx

        try:
            async with self._calling("/readyz") as (client, headers):
                answer = await client.get(
                    f"{self.base_url}/readyz", headers=headers, timeout=timeout_s
                )
        except httpx.HTTPError as exc:
            raise RenderUnavailable(f"render worker unreachable: {exc}") from exc
        if answer.status_code != 200:
            raise RenderUnavailable(f"render worker answered {answer.status_code}")
        return str(answer.json().get("version") or "")

    async def render(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._post("/render", payload)

    async def keyframes(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Sample keyframes and sound measurements from one clip (Creative QC)."""
        return await self._post("/keyframes", payload)

    async def sample_clip(self, clip: dict[str, Any]) -> bytes:
        """One labelled test-pattern clip (sample mode only)."""
        made = await self._post("/sample-clip", clip)
        return base64.b64decode(made["clip_b64"])

    async def render_staged(
        self,
        spec: dict[str, Any],
        sources: dict[str, str],
        load: Callable[[str], bytes],
        out_path: str,
    ) -> dict[str, Any]:
        """Render through a staged job: upload each input on its own, render, download.

        Neither side holds the whole film: inputs go one file at a time (``load``
        reads one asset), and the master streams to ``out_path``. The job is
        removed afterwards, whatever happened. While another film has the worker, this
        one asks again.
        """
        import httpx

        try:
            async with self._calling("a staged render") as (client, headers):
                opened = await client.post(f"{self.base_url}/jobs", headers=headers)
                _raise_for(opened)
                job = f"{self.base_url}/jobs/{opened.json()['job_id']}"
                try:
                    for name, uri in sources.items():
                        data = await work_pools.media(load, uri)
                        sent = await client.put(
                            f"{job}/inputs/{name}", content=data, headers=headers
                        )
                        _raise_for(sent)
                    answer_s = float(opened.json().get("render_answer_s") or self.timeout_s)
                    result = await _in_turn(
                        lambda: client.post(
                            f"{job}/render", json={"spec": spec}, headers=headers, timeout=answer_s
                        )
                    )
                    digest = hashlib.sha256()
                    async with client.stream("GET", f"{job}/master", headers=headers) as response:
                        if response.status_code >= 400:
                            await response.aread()
                            _raise_for(response)
                        with open(out_path, "wb") as out:  # noqa: ASYNC230 - local temp file
                            async for chunk in response.aiter_bytes(1024 * 1024):
                                out.write(chunk)
                                digest.update(chunk)
                    if result.get("sha256") and result["sha256"] != digest.hexdigest():
                        raise RenderFailed("the downloaded master does not match the rendered one")
                    return result
                finally:
                    # Cancelled (a stop, a shutdown), this also ends the worker's FFmpeg.
                    try:
                        await client.delete(job, headers=headers, timeout=DELETE_TIMEOUT_S)
                    except httpx.HTTPError:  # pragma: no cover - the worker sweeps old jobs
                        LOGGER.warning("could not remove render job %s", job)
        except httpx.HTTPError as exc:
            raise RenderUnavailable(f"render worker unreachable: {exc}") from exc

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        import httpx

        try:
            async with self._calling(path) as (client, headers):
                response = await client.post(
                    f"{self.base_url}{path}", json=payload, headers=headers
                )
        except httpx.HTTPError as exc:
            raise RenderUnavailable(f"render worker unreachable: {exc}") from exc
        _raise_for(response)
        return cast("dict[str, Any]", response.json())


async def _in_turn(ask: Callable[[], Awaitable[Any]]) -> dict[str, Any]:
    """Ask for a render until it is this one's turn."""
    until = time.monotonic() + MAX_TURN_WAIT_S
    while True:
        answer = await ask()
        wait = asked_wait_seconds(answer) if answer.status_code == 503 else None
        if wait is None or time.monotonic() + wait > until:
            _raise_for(answer)
            return cast("dict[str, Any]", answer.json())
        await asyncio.sleep(wait)


def _raise_for(response: Any) -> None:
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text[:300]
        message = f"render worker answered {response.status_code}: {detail}"
        raise (UnreadableMedia if response.status_code == 422 else RenderFailed)(message)


def default_client() -> HttpRenderClient:
    """The configured render worker, or RenderUnavailable."""
    url = config.text(RENDER_URL_ENV)
    if not url:
        raise RenderUnavailable(f"{RENDER_URL_ENV} is not set; start the render-worker service")
    return HttpRenderClient(url, api_key=config.text(RENDER_KEY_ENV))
