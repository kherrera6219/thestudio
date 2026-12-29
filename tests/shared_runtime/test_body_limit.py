"""Requests over the size limit are refused, however they are sent."""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

import api_gateway.main as gateway
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from orchestrator import main as orchestrator
from orchestrator.studio.producer import MAX_RUNTIME_S
from orchestrator.studio.production_records import MAX_SCENES, MAX_SHOTS, parse_shot_plan
from orchestrator.studio.script import MAX_SHOT_S
from protocol_bus import mcp_server
from render_worker import main as render_worker
from render_worker import tools

from shared_runtime.body_limit import (
    DEFAULT_MAX_REQUEST_BYTES,
    BodyLimitMiddleware,
    max_request_bytes,
    shown_size,
)

LIMIT = 1000


def _app() -> FastAPI:
    app = FastAPI()
    app.state.seen = 0
    app.add_middleware(BodyLimitMiddleware, max_bytes=LIMIT, larger=((r"/large", 5 * LIMIT),))

    @app.post("/json")
    async def takes_json(body: dict[str, Any]) -> dict[str, int]:
        return {"keys": len(body)}

    @app.post("/large")
    @app.post("/stream")
    async def takes_a_stream(request: Request) -> dict[str, int]:
        app.state.seen = 0
        async for chunk in request.stream():
            app.state.seen += len(chunk)
        return {"bytes": app.state.seen}

    return app


@contextlib.contextmanager
def _serve(app: Any) -> Iterator[str]:
    """A real server: how a refusal reaches the client depends on the connection."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.01)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)


def _chunks(total: int, size: int = 100) -> Iterator[bytes]:
    for _ in range(total // size):
        yield b"x" * size


def test_a_declared_length_over_the_limit_is_refused_with_a_plain_message() -> None:
    with TestClient(_app()) as client:
        refused = client.post("/stream", content=b"x" * (LIMIT + 1))
        assert client.post("/stream", content=b"x" * LIMIT).json() == {"bytes": LIMIT}
    assert refused.status_code == 413
    said = "This request is too large. The most accepted here is 1000 bytes."
    assert refused.json()["detail"] == refused.json()["error"]["message"] == said


@pytest.mark.parametrize("path", ["/json", "/stream"])
def test_a_body_without_a_length_is_cut_off_at_the_limit(path: str) -> None:
    app = _app()
    with TestClient(app) as client:
        refused = client.post(path, content=_chunks(50 * LIMIT))
    # FastAPI answers 400 when reading the body fails; the client must see 413.
    assert refused.status_code == 413
    assert "too large" in refused.json()["detail"]
    assert app.state.seen <= LIMIT


def test_a_path_can_take_more() -> None:
    with TestClient(_app()) as client:
        assert client.post("/large", content=b"x" * 5 * LIMIT).status_code == 200
        assert client.post("/large", content=b"x" * (5 * LIMIT + 1)).status_code == 413
        assert client.post("/large/other", content=b"x" * (LIMIT + 1)).status_code == 413


@pytest.mark.parametrize(("app", "path"), [(_app(), "/json"), (gateway.app, "/v1/productions")])
def test_a_client_that_is_still_sending_gets_the_answer(app: FastAPI, path: str) -> None:
    """Sends all of it before it listens, so a connection cut early hides the answer."""
    with _serve(app) as url:
        for body in (b"x" * 20_000_000, _chunks(20_000_000, 100_000)):
            sent = urllib.request.Request(url + path, data=body, method="POST")
            with pytest.raises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(sent, timeout=20)
            assert refused.value.code == 413
            assert "too large" in json.load(refused.value)["detail"]


def test_a_client_that_waits_for_permission_is_refused_before_it_sends() -> None:
    with _serve(_app()) as url:
        host, port = url.removeprefix("http://").split(":")
        with socket.create_connection((host, int(port)), timeout=5) as raw:
            raw.sendall(
                b"POST /json HTTP/1.1\r\nHost: x\r\nContent-Length: 5000\r\n"
                b"Expect: 100-continue\r\n\r\n"
            )
            assert raw.recv(65536).startswith(b"HTTP/1.1 413 ")


def test_an_error_of_the_service_stays_its_own() -> None:
    async def broken(_scope: Any, _receive: Any, _send: Any) -> None:
        raise RuntimeError("mine")

    with pytest.raises(RuntimeError, match="mine"):
        TestClient(BodyLimitMiddleware(broken, max_bytes=LIMIT)).post("/json", content=b"x")


def test_the_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    assert max_request_bytes() == DEFAULT_MAX_REQUEST_BYTES == 2 * 1024 * 1024
    for bad in ("", "lots", "0", "-5"):
        monkeypatch.setenv("STUDIO_MAX_REQUEST_BYTES", bad)
        assert max_request_bytes() == DEFAULT_MAX_REQUEST_BYTES
    monkeypatch.setenv("STUDIO_MAX_REQUEST_BYTES", "5000")
    assert max_request_bytes() == 5000
    assert shown_size(2 * 1024 * 1024) == "2 MB"
    assert shown_size(1536) == "1.5 KB"


def _limits(app: FastAPI) -> BodyLimitMiddleware:
    (found,) = [m for m in app.user_middleware if m.cls is BodyLimitMiddleware]
    return BodyLimitMiddleware(app, **found.kwargs)


@pytest.mark.parametrize(
    ("app", "path"),
    [
        (gateway.app, "/v1/productions"),
        (orchestrator.app, "/internal/productions"),
        (mcp_server.app, "/send"),
        (render_worker.app, "/sample-clip"),
    ],
)
def test_every_service_that_takes_a_body_refuses_too_much(app: FastAPI, path: str) -> None:
    too_much = b"x" * (_limits(app).limit_for(path) + 1)
    assert len(too_much) <= DEFAULT_MAX_REQUEST_BYTES + 1
    client = TestClient(app)  # without its start-up: nothing may need it before the refusal
    for body in (too_much, iter([too_much[:1000], too_much[1000:]])):
        answer = client.post(path, content=body)
        assert answer.status_code == 413, app.title
        assert "too large" in answer.json()["detail"]


def test_the_gateways_refusal_has_its_usual_headers() -> None:
    answer = TestClient(gateway.app).post("/v1/productions", content=b"x" * 3_000_000)
    assert answer.status_code == 413
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["x-correlation-id"]


def _plan(shots: int, shot_s: float, description: int, per_scene: int) -> list[dict[str, Any]]:
    line = "word " * int(2.5 * shot_s)  # a comfortable speaking pace fills the shot
    return [
        {
            "id": f"sc{first // per_scene:03d}",
            "title": "INT. LIGHTHOUSE KITCHEN - NIGHT",
            "chapter": "The long way back to the harbour",
            "act": "Confrontation",
            "shots": [
                {
                    "id": f"sc{first // per_scene:03d}-sh{number:03d}",
                    "description": "d" * description,
                    "duration_s": shot_s,
                    "style": "photoreal",
                    "characters": ["Marguerite the lighthouse keeper", "Pip the paper boat"],
                    "location": "Lighthouse kitchen",
                    "dialogue": line,
                    "narration": "",
                    "camera": "c" * 80,
                    "vfx": False,
                }
                for number in range(min(per_scene, shots - first))
            ],
        }
        for first in range(0, shots, per_scene)
    ]


def test_the_largest_shot_plan_fits() -> None:
    """The measurement behind the shot plan's own limit."""
    limits = _limits(orchestrator.app)
    room = limits.limit_for("/internal/productions/prod-1/shot-plan")
    # Shots may be shorter than the longest clip, so a long film can have more of them.
    longest = _plan(int(MAX_RUNTIME_S / 8), 8, 300, 20)
    most = _plan(MAX_SHOTS, MAX_SHOT_S, 600, MAX_SHOTS // MAX_SCENES)
    sizes = []
    for scenes in (longest, most):
        parse_shot_plan(scenes)  # the studio takes it
        sizes.append(len(json.dumps({"scenes": scenes}).encode()))
    assert DEFAULT_MAX_REQUEST_BYTES < sizes[0] < sizes[1] < room


def test_the_render_worker_takes_the_media_it_is_meant_to() -> None:
    limits = _limits(render_worker.app)
    media = tools.limits()["max_input_bytes"]
    assert limits.limit_for("/render") > media * 4 // 3
    assert limits.limit_for("/keyframes") > media * 4 // 3
    assert limits.limit_for("/jobs/" + "a" * 32 + "/inputs/clip.mp4") == media
    assert limits.limit_for("/jobs") == DEFAULT_MAX_REQUEST_BYTES
    # The spec of a film carries no media; the longest cut has far less than this.
    assert limits.limit_for("/jobs/" + "a" * 32 + "/render") == DEFAULT_MAX_REQUEST_BYTES
