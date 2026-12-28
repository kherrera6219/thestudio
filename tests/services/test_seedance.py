"""Seedance, the third video model. BytePlus is mocked: no order leaves this computer."""

from __future__ import annotations

import asyncio
import importlib
import json

import httpx
import pytest

mp = importlib.import_module("orchestrator.studio.media_providers")
gen = importlib.import_module("orchestrator.studio_generation")
routing = importlib.import_module("orchestrator.studio.routing")
seedance = importlib.import_module("orchestrator.studio.providers.seedance")

MP4 = b"\x00\x00\x00 ftyp seed"
DONE = {
    "id": "cgt-1",
    "status": "succeeded",
    "model": "dreamina-seedance-2-6-261215",
    "content": {"video_url": "https://files.example/v.mp4"},
    "usage": {"completion_tokens": 130_000},
}


def _provider(handler, **kwargs):
    return seedance.SeedanceVideoProvider(
        api_key="ark-test",
        per_million_tokens=10,
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        poll_seconds=0,
        **kwargs,
    )


def _flow(final: dict, *, polls: int = 1, seen: list | None = None):
    asked = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"id": "cgt-1"})
        if request.url.path.endswith("/tasks/cgt-1"):
            asked["count"] += 1
            running = asked["count"] < polls
            return httpx.Response(200, json={"status": "running"} if running else final)
        return httpx.Response(200, content=MP4)

    return handler


def _film(handler, **request):
    order = mp.MediaRequest(
        kind=mp.MediaKind.VIDEO, prompt="a lighthouse", **{"duration_s": 5.2, **request}
    )
    limits = {"max_polls": 3}
    return asyncio.run(_provider(handler, **limits).generate(order))


def test_it_orders_waits_and_downloads(monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_SEEDANCE_BASE_URL", raising=False)
    monkeypatch.delenv("STUDIO_SEEDANCE_VIDEO_MODEL", raising=False)
    seen: list[httpx.Request] = []
    pictures = [{"bytesBase64Encoded": "QUJD", "mimeType": "image/jpeg"}, {"other": 1}] + [
        {"bytesBase64Encoded": "WA=="}
    ] * 12
    result = _film(
        _flow(DONE, polls=2, seen=seen),
        aspect_ratio="9:16",
        options={"reference_images": pictures},
    )
    assert result.content == MP4 and result.provider == "seedance" and result.duration_s == 6
    # Billed by the tokens the task used.
    assert result.cost_usd == pytest.approx(1.3) and result.metadata["billed_by_provider"]
    order = json.loads(seen[0].content)
    assert seen[0].url.host == "ark.ap-southeast.bytepluses.com"
    assert (order["ratio"], order["duration"], order["watermark"]) == ("9:16", 6, False)
    assert order["content"][0] == {"type": "text", "text": "a lighthouse"}
    assert len(order["content"]) == 10
    assert order["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"
    # The key goes to BytePlus, not to the address of the finished file.
    assert seen[1].headers["authorization"] == "Bearer ark-test"
    assert "authorization" not in seen[-1].headers


@pytest.mark.parametrize(
    ("final", "error"),
    [
        ({"status": "failed", "error": {"code": "OutputVideoSensitiveContentDetected"}}, "Refusal"),
        ({"status": "failed", "usage": {"completion_tokens": 0}}, "NotCharged"),
        ({"status": "expired", "error": {"message": "too slow"}}, "Error"),
        ({"status": "succeeded", "content": {}}, "Charged"),
        ({"status": "running"}, "Charged"),
    ],
)
def test_how_a_task_can_end(final, error) -> None:
    with pytest.raises((mp.ProviderError, mp.ProviderRefusal)) as info:
        _film(_flow(final))
    assert type(info.value).__name__ == f"Provider{error}"


def test_answers_that_are_no() -> None:
    def answer(status, text):
        return lambda _request: httpx.Response(status, text=text)

    with pytest.raises(mp.ProviderRefusal):
        _film(answer(400, "InputImageSensitiveContentDetected"))
    with pytest.raises(mp.ProviderRejected):
        _film(answer(401, "bad key"))
    with pytest.raises(mp.ProviderError, match="task id"):
        _film(lambda _request: httpx.Response(200, json={}))

    def no_file(request):
        if request.url.host == "files.example":
            return httpx.Response(404)
        return _flow(DONE)(request)

    with pytest.raises(mp.ProviderCharged, match="404"):
        _film(no_file)


def test_the_estimate_and_the_limits() -> None:
    provider = _provider(_flow(DONE))
    six = mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="p", duration_s=6)
    assert provider.estimate_cost(six) == pytest.approx(1.31, abs=0.01)
    assert [seedance.clip_seconds(s) for s in (None, 1, 9.1, 40)] == [8, 4, 10, 15]
    with pytest.raises(ValueError, match="key"):
        seedance.SeedanceVideoProvider(api_key="", per_million_tokens=1)
    with pytest.raises(ValueError, match="video"):
        asyncio.run(provider.generate(mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="p")))


def test_it_joins_with_a_key_and_stands_in_for_grok(monkeypatch) -> None:
    for name in ("STUDIO_MEDIA_PROVIDER", "XAI_API_KEY", "SEEDANCE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    registry = gen.registry_for({"gemini_api_key": "g", "seedance_api_key": "s"})
    names = registry.provider_names(mp.MediaKind.VIDEO)
    assert names == ["gemini", "seedance"]
    long = {"id": "a", "duration_s": 12}
    assert routing.route_shot(long, names).provider == "seedance"
    assert routing.route_shot(long, ["gemini", "xai", "seedance"]).provider == "xai"
    assert routing.route_shot({"id": "b", "dialogue": "Hi"}, names).provider == "gemini"
