"""Refuse a request whose body is too large, before anything reads it into memory.

Pure ASGI middleware on the standard library only, so that every service can use it. A declared
``Content-Length`` over the limit is refused at once. Otherwise the bytes are counted as they
pass, so a chunked request, or one that lies about its length, is cut off at the limit. Nothing
is kept: what fits goes straight on to the service.

Most requests are small JSON. A path that takes more names its own limit in ``larger``.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable, MutableMapping, Sequence
from typing import Any

from shared_runtime import api_errors

type Scope = MutableMapping[str, Any]
type Message = MutableMapping[str, Any]
type Receive = Callable[[], Awaitable[Message]]
type Send = Callable[[Message], Awaitable[None]]
type App = Callable[[Scope, Receive, Send], Awaitable[None]]

DEFAULT_MAX_REQUEST_BYTES = 2 * 1024 * 1024
# How much of a refused body, and for how long, is still read and thrown away. A client that is
# cut off while it sends sees a broken connection instead of the answer.
DRAIN_BYTES = 32 * 1024 * 1024
DRAIN_SECONDS = 10.0


class BodyTooLarge(Exception):
    """The body went over the limit while it was being read."""


def bytes_setting(name: str, default: int) -> int:
    """A size from the environment; the default when it is missing, not a number or not above 0."""
    try:
        value = int(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default


def max_request_bytes() -> int:
    """What a request may hold unless its path says otherwise (``STUDIO_MAX_REQUEST_BYTES``)."""
    return bytes_setting("STUDIO_MAX_REQUEST_BYTES", DEFAULT_MAX_REQUEST_BYTES)


def shown_size(size: int) -> str:
    """A size for a person: 2 MB, 1.5 GB, 900 KB."""
    for unit, factor in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if size >= factor:
            return f"{size / factor:.1f}".removesuffix(".0") + f" {unit}"
    return f"{size} bytes"


class BodyLimitMiddleware:
    """``larger``: (pattern for the whole path, limit) pairs; the first that matches counts."""

    def __init__(
        self,
        app: App,
        *,
        max_bytes: int | None = None,
        larger: Sequence[tuple[str, int]] = (),
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes or max_request_bytes()
        self.larger = [(re.compile(pattern), limit) for pattern, limit in larger]

    def limit_for(self, path: str) -> int:
        """The most bytes a request to this path may have."""
        for pattern, limit in self.larger:
            if pattern.fullmatch(path):
                return limit
        return self.max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.limit_for(scope["path"])
        declared = _declared_length(scope)
        if declared > limit:
            # "Expect: 100-continue" means the client waits for this answer before it sends.
            waits = any(name == b"expect" for name, _ in scope.get("headers") or ())
            await _refuse(scope, receive, send, limit, more=not waits and declared <= DRAIN_BYTES)
            return

        read = 0
        too_large = started = more = False

        async def counted() -> Message:
            nonlocal read, too_large, more
            if too_large:
                raise BodyTooLarge
            message = await receive()
            if message["type"] == "http.request":
                read += len(message.get("body") or b"")
                more = bool(message.get("more_body"))
                if read > limit:
                    too_large = True
                    raise BodyTooLarge
            return message

        async def answered(message: Message) -> None:
            nonlocal started
            # The service may have turned the cut-off body into an answer of its own.
            if too_large and not started:
                return
            started = True
            await send(message)

        try:
            await self.app(scope, counted, answered)
        except Exception:
            # An error of the service's own is not ours to answer.
            if not too_large or started:
                raise
        if too_large and not started:
            await _refuse(scope, receive, send, limit, more=more)


def _declared_length(scope: Scope) -> int:
    for name, value in scope.get("headers") or ():
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:  # the server refuses these before they get here
                return 0
    return 0


async def _refuse(scope: Scope, receive: Receive, send: Send, limit: int, *, more: bool) -> None:
    """Answer 413. ``more``: the client is still sending, so read that before the answer ends."""
    detail = f"This request is too large. The most accepted here is {shown_size(limit)}."
    body = api_errors.to_bytes(
        api_errors.error_body(
            detail, code="request_too_large", request_id=api_errors.request_id_of(scope)
        )
    )
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        (b"connection", b"close"),
    ]
    await send({"type": "http.response.start", "status": 413, "headers": headers})
    if more:
        await _drain(receive)
    await send({"type": "http.response.body", "body": body})


async def _drain(receive: Receive) -> None:
    dropped = 0
    try:
        async with asyncio.timeout(DRAIN_SECONDS):
            while dropped <= DRAIN_BYTES:
                message = await receive()
                if message["type"] != "http.request" or not message.get("more_body"):
                    return
                dropped += len(message.get("body") or b"")
    except TimeoutError:
        return
