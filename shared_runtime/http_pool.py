"""Connections that calls share, instead of a new one for each call.

    async with httpx.AsyncClient(timeout=10, transport=http_pool.shared("orchestrator")) as client:

Only the connections are shared. Each call still has a client of its own, so its time limits,
its cookies and whether it follows redirects stay its own; a provider can't recognize a
caller by a cookie it left earlier. Closing such a client leaves the connections open;
``close`` closes them when the service stops. Connections belong to an event loop, so each
loop has its own.

A connection that waits in the pool can be closed by the other side just as a request goes out.
Then nobody knows whether the request was read. ``GET`` and ``HEAD`` are asked once more. Any
other request is never sent again: it may be a paid order, or a change that was made. It
fails with ``ConnectionWasClosed``. To make that rare, a connection waits a shorter time than
the servers do (``IDLE_SECONDS``).
"""

from __future__ import annotations

import asyncio
import ssl
import threading
from typing import Any, Final

import httpx

# uvicorn, which runs our own services and many local model servers, closes a connection after
# five idle seconds; the AI providers wait for minutes.
IDLE_SECONDS: Final[float] = 4.0
LIMITS: Final = httpx.Limits(
    max_connections=100, max_keepalive_connections=20, keepalive_expiry=IDLE_SECONDS
)
_SAFE_TO_REPEAT: Final[frozenset[str]] = frozenset({"GET", "HEAD"})
_CUT_OFF: Final = (httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)


class ConnectionWasClosed(httpx.RemoteProtocolError):
    """A connection from the pool was gone when the request was sent. It is not sent again."""


class _Noted:
    """Whether a request got a new connection. httpcore tells this through ``trace``."""

    def __init__(self) -> None:
        self.is_new = False

    def note(self, event: str, _info: dict[str, Any]) -> None:
        if event == "connection.connect_tcp.started":
            self.is_new = True

    async def anote(self, event: str, info: dict[str, Any]) -> None:
        self.note(event, info)


def _may_repeat(request: httpx.Request, noted: _Noted, exc: httpx.TransportError) -> bool:
    """True to send it once more; raises when that is not safe."""
    if noted.is_new:
        raise exc
    if request.method not in _SAFE_TO_REPEAT:
        raise ConnectionWasClosed(
            f"the connection was closed while the request went out ({type(exc).__name__})",
            request=request,
        ) from exc
    return True


# The clients that own the connections. Asking one for the way to an address also finds the
# proxy that the environment names, as a client without a transport does.
_async_owners: dict[asyncio.AbstractEventLoop, dict[str, httpx.AsyncClient]] = {}
_owners: dict[str, httpx.Client] = {}
_lock: Final = threading.Lock()


def _owner_here(name: str, verify: ssl.SSLContext | bool) -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    if loop not in _async_owners:
        for gone in [one for one in list(_async_owners) if one.is_closed()]:
            _async_owners.pop(gone, None)
    owners = _async_owners.setdefault(loop, {})
    if name not in owners:
        owners[name] = httpx.AsyncClient(limits=LIMITS, verify=verify)
    return owners[name]


class _Shared(httpx.AsyncBaseTransport):
    def __init__(self, name: str, verify: ssl.SSLContext | bool) -> None:
        self._name = name
        self._verify = verify

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        way = _owner_here(self._name, self._verify)._transport_for_url(request.url)
        noted = _Noted()
        request.extensions = {**request.extensions, "trace": noted.anote}
        try:
            return await way.handle_async_request(request)
        except _CUT_OFF as exc:
            _may_repeat(request, noted, exc)
        return await way.handle_async_request(request)


class _SharedSync(httpx.BaseTransport):
    def __init__(self, name: str) -> None:
        self._name = name

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        with _lock:
            if self._name not in _owners:
                _owners[self._name] = httpx.Client(limits=LIMITS)
            way = _owners[self._name]._transport_for_url(request.url)
        noted = _Noted()
        request.extensions = {**request.extensions, "trace": noted.note}
        try:
            return way.handle_request(request)
        except _CUT_OFF as exc:
            _may_repeat(request, noted, exc)
        return way.handle_request(request)


def shared(name: str, *, verify: ssl.SSLContext | bool = True) -> httpx.AsyncBaseTransport:
    """The connections called ``name`` of the running event loop, for one ``AsyncClient``.

    Give each kind of call its own name, so that long ones can't use up what quick ones need.
    """
    return _Shared(name, verify)


def shared_sync(name: str) -> httpx.BaseTransport:
    """The same for calls from threads: all threads share them."""
    return _SharedSync(name)


async def close() -> None:
    """Close the connections of this event loop, and those of the threads."""
    for owner in (_async_owners.pop(asyncio.get_running_loop(), None) or {}).values():
        await owner.aclose()
    with _lock:
        gone = list(_owners.values())
        _owners.clear()
    for one in gone:
        one.close()
