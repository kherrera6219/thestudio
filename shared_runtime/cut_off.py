"""Let the caller see that an answer broke off.

Starlette's ``@app.middleware("http")`` ends the answer in the normal way when the service fails
in the middle of it, and raises only afterwards. A download without a known length, such as an
export, then looks finished to a browser. With this the connection is closed instead.

Add it twice: first of all middleware, where it notes the failure, and last of all, where it
holds back the normal end.
"""

from __future__ import annotations

from .body_limit import App, Message, Receive, Scope, Send

_FAILURES = "studio.cut_off"


class AnswerCutOff(Exception):
    """The service failed in the middle of its answer."""


class CutOffMiddleware:
    """Pure ASGI, no dependencies."""

    def __init__(self, app: App) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if _FAILURES in scope:  # the inner one
            try:
                await self.app(scope, receive, send)
            except Exception as exc:
                scope[_FAILURES].append(exc)
                raise
            return

        failures: list[Exception] = []
        scope[_FAILURES] = failures
        started = False

        async def passed_on(message: Message) -> None:
            nonlocal started
            ends = message["type"] == "http.response.body" and not message.get("more_body")
            if ends and started and failures:
                raise AnswerCutOff from failures[0]
            started = started or message["type"] == "http.response.start"
            await send(message)

        await self.app(scope, receive, passed_on)
