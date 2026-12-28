"""What leaves the orchestrator with a request: ours carries the trace, a provider's does not.

A trace header or reference number on a call to an AI provider would tell that company which
calls belong to one film. Every provider client runs here inside an active trace and with a
reference number set, and what it hands to the network is searched for both.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ALWAYS_ON

from services.orchestrator.orchestrator import (
    llm_delegation,
    protocol_bus_producer,
    studio_intake,
    tracing,
)
from services.orchestrator.orchestrator.llm_delegation import health
from services.orchestrator.orchestrator.render_client import HttpRenderClient
from services.orchestrator.orchestrator.studio import media_providers as mp
from services.orchestrator.orchestrator.studio.providers import elevenlabs, gemini, seedance, xai
from shared_runtime import reference

ORCHESTRATOR = Path(tracing.__file__).parent
REFERENCE = "k7f3-92qd-4m8x"
OURS = re.compile(r"trace|baggage|b3|request-id|correlation|x-studio|x-agent", re.IGNORECASE)
FILE_URI = "https://generativelanguage.googleapis.com/v1beta/files/abc-1:download?alt=media"
MADE = {"data": base64.b64encode(b"\x00\x01" * 24000).decode(), "mime_type": "audio/pcm"}


class Network:
    """The last step before the wire, below anything that could add a header."""

    def __init__(self) -> None:
        self.sent: list[httpx.Request] = []

    def answer(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if ":download" in url or url.endswith(".mp4"):
            return httpx.Response(200, content=b"film")
        if url.endswith("/interactions"):
            wanted = json.loads(request.content).get("response_format", {}).get("type", "audio")
            block = {"uri": FILE_URI} if wanted == "video" else MADE
            steps = [{"type": "model_output", "content": [{"type": wanted, **block}]}]
            return httpx.Response(200, json={"id": "i-1", "status": "completed", "steps": steps})
        if url.endswith("/contents/generations/tasks"):
            return httpx.Response(200, json={"id": "t-1"})
        if url.endswith("/tasks/t-1"):
            clip = {"video_url": "https://files.example/clip.mp4"}
            return httpx.Response(200, json={"status": "succeeded", "content": clip})
        if url.endswith("/videos/generations"):
            return httpx.Response(200, json={"request_id": "v-1"})
        if "/videos/" in url:
            video = {"url": "https://files.x.ai/clip.mp4", "duration": 5}
            return httpx.Response(200, json={"status": "done", "video": video})
        if "/files/" in url:
            return httpx.Response(200, json={"state": "ACTIVE"})
        if url.endswith("/sound-generation"):
            return httpx.Response(200, content=b"sound")
        return httpx.Response(200, json={"version": "3.0.0"})


@pytest.fixture
def network():
    made = Network()
    # The gateway's tests, in the same process, may have it on.
    everything = HTTPXClientInstrumentor()
    was_on = everything.is_instrumented_by_opentelemetry
    if was_on:
        everything.uninstrument()

    async def send(_self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        made.sent.append(request)
        return made.answer(request)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
        yield made
        if everything.is_instrumented_by_opentelemetry:
            everything.uninstrument()
    if was_on:
        everything.instrument()


@pytest.fixture
def trace_id(monkeypatch):
    """The orchestrator as it starts with tracing on, inside one traced request."""
    monkeypatch.delenv("OTEL_SDK_DISABLED", raising=False)
    monkeypatch.setenv("OTEL_TRACING_ENABLED", "true")
    monkeypatch.setattr(trace, "set_tracer_provider", lambda _provider: None)
    assert tracing.configure_tracing(FastAPI(), service_name="orchestrator")
    span = TracerProvider(sampler=ALWAYS_ON).get_tracer("test").start_span("a film")
    assert span.get_span_context().is_valid
    with trace.use_span(span, end_on_exit=True), reference.using(REFERENCE):
        yield f"{span.get_span_context().trace_id:032x}"


def assert_nothing_of_ours(request: httpx.Request, trace_id: str) -> None:
    named = [name for name in request.headers if OURS.search(name)]
    assert not named, f"{request.url.host} was sent {named}"
    whole = f"{request.url}{request.headers.raw}{request.content!r}"
    assert trace_id not in whole and REFERENCE not in whole


RATES = studio_intake.studio_rates()


def _gemini(kind):
    return gemini.GeminiMediaProvider(kind, api_key="test-key", rates=RATES, poll_seconds=0)


MEDIA = {
    "gemini image": (lambda: _gemini(mp.MediaKind.IMAGE), mp.MediaKind.IMAGE, 1),
    "gemini video": (lambda: _gemini(mp.MediaKind.VIDEO), mp.MediaKind.VIDEO, 4),
    "gemini voice": (lambda: _gemini(mp.MediaKind.VOICE), mp.MediaKind.VOICE, 1),
    "gemini music": (lambda: _gemini(mp.MediaKind.MUSIC), mp.MediaKind.MUSIC, 1),
    "xai video": (
        lambda: xai.XaiVideoProvider(
            api_key="test-key", video_per_second=0.1, video_720p_per_second=0.1, poll_seconds=0
        ),
        mp.MediaKind.VIDEO,
        3,
    ),
    "seedance video": (
        lambda: seedance.SeedanceVideoProvider(
            api_key="test-key", per_million_tokens=1, poll_seconds=0
        ),
        mp.MediaKind.VIDEO,
        3,
    ),
    "elevenlabs effects": (
        lambda: elevenlabs.ElevenLabsSfxProvider(api_key="test-key", sfx_per_second=0.1),
        mp.MediaKind.SFX,
        1,
    ),
}


@pytest.mark.parametrize("client", MEDIA)
def test_a_media_provider_gets_no_trace_and_no_reference(client, network, trace_id) -> None:
    make, kind, calls = MEDIA[client]
    asyncio.run(make().generate(mp.MediaRequest(kind=kind, prompt="a paper boat", duration_s=5)))
    assert len(network.sent) == calls  # the order, its polls, its download and its deletion
    for request in network.sent:
        assert_nothing_of_ours(request, trace_id)


@pytest.mark.parametrize("provider", ["openai", "anthropic", "gemini", "ollama"])
def test_a_writing_provider_gets_no_trace_and_no_reference(
    provider, network, trace_id, monkeypatch
) -> None:
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setattr(llm_delegation, name, "test-key")
    call = getattr(llm_delegation, f"_call_{provider}")
    asyncio.run(call("some-model", "a paper boat", call_context="scriptwriter"))
    assert len(network.sent) == 1
    assert_nothing_of_ours(network.sent[0], trace_id)


def test_the_provider_check_at_start_sends_no_trace(network, trace_id, monkeypatch) -> None:
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(name, "test-key")
    asyncio.run(health.run_provider_preflight())
    assert len(network.sent) == 3
    for request in network.sent:
        assert_nothing_of_ours(request, trace_id)


def test_a_provider_is_never_shown_the_cookie_it_left(network, trace_id, monkeypatch) -> None:
    """Calls share connections, not a cookie jar: with one it could tell which belong together."""
    answer = network.answer

    def with_cookie(request: httpx.Request) -> httpx.Response:
        found = answer(request)
        found.headers["set-cookie"] = "who=the-same-studio; Path=/"
        return found

    monkeypatch.setattr(network, "answer", with_cookie)
    monkeypatch.setattr(llm_delegation, "OPENAI_API_KEY", "test-key")

    async def twice_each() -> None:
        for make, kind, _ in MEDIA.values():
            for _ in range(2):
                await make().generate(mp.MediaRequest(kind=kind, prompt="a boat", duration_s=5))
        for _ in range(2):
            await llm_delegation._call_openai("some-model", "a boat", call_context="writer")

    asyncio.run(twice_each())
    # Within one order a download may carry it; the next order starts without.
    orders = [request for request in network.sent if request.method == "POST"]
    assert len(orders) == 2 * (len(MEDIA) + 1)
    assert not [request.url for request in orders if "cookie" in request.headers]


def test_our_own_services_do_get_both(network, trace_id, monkeypatch) -> None:
    asyncio.run(HttpRenderClient("http://render-worker:8013").version(3))
    [request] = network.sent
    assert trace_id in request.headers["traceparent"]
    assert request.headers["x-request-id"] == REFERENCE

    seen = []

    def bus(_transport, request):
        seen.append(request.headers)
        raise httpx.ConnectError("no bus here")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", bus)
    bus_settings = SimpleNamespace(protocol_bus_url="http://protocol-bus-mcp:8000")
    protocol_bus_producer.fetch_lane_activity(settings=bus_settings)
    [headers] = seen
    assert trace_id in headers["traceparent"] and headers["x-request-id"] == REFERENCE


def test_this_test_would_see_a_library_that_adds_the_header(network, trace_id) -> None:
    """The gateway traces every httpx call. Doing so here is the mistake to catch."""
    HTTPXClientInstrumentor().instrument()
    asyncio.run(
        _gemini(mp.MediaKind.IMAGE).generate(
            mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="a paper boat")
        )
    )
    with pytest.raises(AssertionError, match="traceparent"):
        assert_nothing_of_ours(network.sent[0], trace_id)


def test_every_place_that_calls_out_is_known() -> None:
    """A new client belongs in the lists above, or to our own services through own_calls."""
    calls_out = re.compile(
        r"httpx\.(AsyncClient|Client|get|post|request|stream)\("
        r"|urlopen\(|\brequests\.\w+\(|aiohttp|http\.client"
    )
    found = {
        str(path.relative_to(ORCHESTRATOR))
        for path in ORCHESTRATOR.rglob("*.py")
        if calls_out.search(path.read_text(encoding="utf-8"))
    }
    providers = {
        "llm_delegation/health.py",
        "llm_delegation/transport.py",
        "studio/providers/elevenlabs.py",
        "studio/providers/gemini.py",
        "studio/providers/seedance.py",
        "studio/providers/xai.py",
    }
    own = {"protocol_bus_producer.py", "render_client.py"}
    assert found == providers | own
    for name in providers:
        assert "own_calls" not in (ORCHESTRATOR / name).read_text(encoding="utf-8")
    for name in own:
        assert "own_calls.calling(" in (ORCHESTRATOR / name).read_text(encoding="utf-8")


def test_the_orchestrator_has_no_library_that_traces_every_call() -> None:
    for path in ORCHESTRATOR.parent.glob("requirements*"):
        assert "instrumentation-httpx" not in path.read_text(encoding="utf-8"), path.name
        assert "instrumentation-urllib" not in path.read_text(encoding="utf-8"), path.name
