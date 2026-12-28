"""Calls share a few connections, and a request that costs something is never sent twice."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable

import httpx
import pytest

from services.orchestrator.orchestrator import protocol_bus_producer
from services.orchestrator.orchestrator.llm_delegation import transport
from services.orchestrator.orchestrator.render_client import HttpRenderClient
from services.orchestrator.orchestrator.studio import media_providers as mp
from services.orchestrator.orchestrator.studio.providers import (
    elevenlabs,
    gemini,
    ordering,
    seedance,
    xai,
)
from shared_runtime import http_pool

ANSWER = b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 2\r\n\r\n{}"


class Server:
    """A real server on a real port. It counts connections and what comes in over them."""

    def __init__(self, *, hangs_up_after: int | None = None) -> None:
        self.connections = 0
        self.requests: list[str] = []
        self.open: set[asyncio.StreamWriter] = set()
        # After this many answers it reads one more request and hangs up instead of answering.
        self.hangs_up_after = hangs_up_after

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self.open.add(writer)
        answered = 0
        try:
            while head := await reader.readuntil(b"\r\n\r\n"):
                lines = head.decode().lower().split("\r\n")
                size = [line.split(":")[1] for line in lines if line.startswith("content-length:")]
                await reader.readexactly(int(size[0]) if size else 0)
                self.requests.append(head.decode().split(" ")[0])
                if answered == self.hangs_up_after:
                    self.hangs_up_after = None
                    return
                await asyncio.sleep(0.002)
                writer.write(ANSWER)
                answered += 1
        except asyncio.IncompleteReadError, ConnectionError:
            pass
        finally:
            self.open.discard(writer)
            writer.close()

    async def __aenter__(self) -> Server:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_: object) -> None:
        self._server.close()


def _hundred(call: Callable[[Server], Awaitable[object]], *, at_once: int = 5) -> Server:
    async def run() -> Server:
        async with Server() as server:
            for _ in range(100 // at_once):
                await asyncio.gather(*(call(server) for _ in range(at_once)))
            assert len(server.requests) == 100
            await http_pool.close()
            await asyncio.sleep(0.05)
            assert not server.open, "closing the pool closes its connections"
        return server

    return asyncio.run(run())


def _from_provider(module) -> Callable[[Server], Awaitable[object]]:
    async def call(server: Server) -> object:
        async with module._default_client() as client:
            return await client.get(server.url)

    return call


async def _write(server: Server) -> object:
    return await transport._post_once(
        server.url, json_payload={"a": 1}, headers={}, timeout=5, params=None
    )


async def _from_gateway(server: Server) -> object:
    from api_gateway import proxy

    async with proxy.create_internal_client(timeout=5) as client:
        return await client.get(server.url)


@pytest.mark.parametrize(
    "call",
    [
        _from_gateway,
        lambda server: HttpRenderClient(server.url).version(5),
        _write,
        _from_provider(gemini),
        _from_provider(xai),
        _from_provider(seedance),
        _from_provider(elevenlabs),
        lambda server: asyncio.to_thread(
            protocol_bus_producer._ask, "GET", server.url, headers={}, timeout=5
        ),
    ],
    ids=["gateway", "render worker", "writing", "gemini", "xai", "seedance", "elevenlabs", "bus"],
)
def test_a_hundred_calls_share_a_few_connections(call) -> None:
    assert _hundred(call).connections <= 5


def test_a_server_that_hung_up_meanwhile_is_noticed_before_sending() -> None:
    async def run() -> None:
        async with Server() as server:
            await _write(server)
            for writer in list(server.open):
                writer.close()
            await asyncio.sleep(0.05)
            await _write(server)
            assert (server.connections, server.requests) == (2, ["POST", "POST"])

    asyncio.run(run())


def _after_one_answer(call: Callable[[Server], Awaitable[object]]) -> tuple[list[str], object]:
    """What the server got, and what came back, when it hangs up on a request over an old
    connection: the moment in which nobody knows whether the request was read."""

    async def run() -> tuple[list[str], object]:
        async with Server(hangs_up_after=1) as server:
            assert await call(server)
            try:
                found = await call(server)
            except Exception as exc:
                found = exc
            return server.requests, found

    return asyncio.run(run())


def test_a_paid_text_is_not_ordered_twice(caplog) -> None:
    def call(server: Server) -> Awaitable[object]:
        return transport._post_with_retry(
            server.url, json_payload={}, headers={}, timeout=5, call_context="the script"
        )

    requests, found = _after_one_answer(call)
    assert requests == ["POST", "POST"] and found is None  # the second one was not repeated
    assert "not sent again" in caplog.text


def test_a_paid_clip_is_not_ordered_twice_and_counts() -> None:
    async def call(server: Server) -> object:
        async with xai._default_client() as client:
            return await ordering.send_order(
                client, server.url, provider="xai", label="xAI", price=0.4, json={}
            )

    requests, found = _after_one_answer(call)
    assert requests == ["POST", "POST"]
    assert isinstance(found, mp.ProviderCharged) and found.cost_usd == 0.4


def test_a_question_is_asked_once_more() -> None:
    requests, found = _after_one_answer(_from_provider(gemini))
    assert requests == ["GET", "GET", "GET"]
    assert isinstance(found, httpx.Response) and found.status_code == 200


def test_a_new_connection_that_fails_keeps_its_own_error() -> None:
    async def run() -> None:
        async with Server(hangs_up_after=0) as server:
            with pytest.raises(httpx.RemoteProtocolError) as failed:
                await _write(server)
            assert not isinstance(failed.value, http_pool.ConnectionWasClosed)

    asyncio.run(run())


def test_each_loop_and_the_threads_have_their_own(monkeypatch) -> None:
    """Connections of a loop that is gone must never be used in the next one."""
    for _ in range(3):
        _hundred(_from_provider(gemini), at_once=2)
    assert not http_pool._owners and threading.active_count() < 50


def test_the_proxy_of_the_environment_is_still_used(monkeypatch) -> None:
    async def run() -> list[str]:
        async with Server() as proxy:
            monkeypatch.setenv("HTTP_PROXY", proxy.url)
            monkeypatch.delenv("NO_PROXY", raising=False)
            monkeypatch.delenv("no_proxy", raising=False)
            transport_ = http_pool.shared("through a proxy")
            async with httpx.AsyncClient(transport=transport_) as client:
                await client.get("http://studio.example/")
            return proxy.requests

    assert asyncio.run(run()) == ["GET"]
