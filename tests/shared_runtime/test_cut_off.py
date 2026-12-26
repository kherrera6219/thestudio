"""An answer that breaks off must not look finished to the caller."""

from __future__ import annotations

import http.client
import socket
import threading
import time
from collections.abc import Iterator

import api_gateway.main as gateway
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from orchestrator import main as orchestrator

from shared_runtime.cut_off import CutOffMiddleware
from shared_runtime.reference import ReferenceMiddleware


def _pieces(*, breaks: bool) -> Iterator[bytes]:
    yield b"first"
    if breaks:
        raise OSError("the store went away")
    yield b"last"


def _like(service: FastAPI) -> FastAPI:
    """An app with the service's own middleware around two streams, one of which breaks off."""
    app = FastAPI()
    app.user_middleware = list(service.user_middleware)
    app.get("/whole")(lambda: StreamingResponse(_pieces(breaks=False)))
    app.get("/broken")(lambda: StreamingResponse(_pieces(breaks=True)))
    return app


@pytest.mark.parametrize("service", [gateway.app, orchestrator.app], ids=["gateway", "studio"])
def test_a_broken_answer_is_not_ended_as_a_whole_one(service: FastAPI) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(_like(service), log_level="critical"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            while not server.started:
                time.sleep(0.01)

            def read(path: str) -> bytes:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                connection.request("GET", path)
                return connection.getresponse().read()

            assert read("/whole") == b"firstlast"
            with pytest.raises(http.client.IncompleteRead):
                read("/broken")
            assert read("/whole") == b"firstlast"  # the service goes on
        finally:
            server.should_exit = True
            thread.join(timeout=10)


@pytest.mark.parametrize("service", [gateway.app, orchestrator.app], ids=["gateway", "studio"])
def test_the_note_is_taken_inside_all_others(service: FastAPI) -> None:
    kinds = [m.cls for m in service.user_middleware]  # outermost first
    assert kinds.count(CutOffMiddleware) == 2
    # Only the reference number is taken before it, so that its own log lines have one.
    assert kinds[:2] == [ReferenceMiddleware, CutOffMiddleware]
