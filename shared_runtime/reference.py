"""The reference number: one id that a request, and all work it starts, carries everywhere.

The console makes it (or the first service that is asked), every service passes it on in
``x-request-id``, a job keeps it in the database, and every log line written meanwhile has it
as ``request_id``. An error shows it to the person, so one number finds the whole story.

It goes to the studio's own services only. Standard library only: every service uses it.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from . import api_errors
from .audit_identity import REQUEST_ID_HEADER, new_request_id

# Copied into tasks and threads that are started meanwhile.
current: ContextVar[str] = ContextVar("studio_reference", default="")


@contextmanager
def using(request_id: str) -> Iterator[None]:
    """Everything logged inside belongs to ``request_id``. Empty: what it belonged to before."""
    if not request_id:
        yield
        return
    token = current.set(request_id)
    try:
        yield
    finally:
        current.reset(token)


def of_job() -> str:
    """The number of a new job: that of the request, or its own when nobody asked for it."""
    return current.get() or new_request_id()


def headers(more: Mapping[str, str] | None = None) -> dict[str, str]:
    """For a call to another of the studio's own services. Never for a provider."""
    found = current.get()
    return {**(more or {}), **({REQUEST_ID_HEADER: found} if found else {})}


class ReferenceMiddleware:
    """Take or make the number of each request. Add it last, so that it runs first."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            # Not taken back afterwards: the server logs a crash after this has ended. Each
            # request has a context of its own.
            current.set(api_errors.request_id_of(scope))
        await self.app(scope, receive, send)
