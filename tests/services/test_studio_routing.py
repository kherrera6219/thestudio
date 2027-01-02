"""theStudio build-out PR 11: multi-model routing, the provider registry and Grok Imagine."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

mp = importlib.import_module("orchestrator.studio.media_providers")
routing = importlib.import_module("orchestrator.studio.routing")
xai = importlib.import_module("orchestrator.studio.providers.xai")
providers = importlib.import_module("orchestrator.studio.providers")
gen = importlib.import_module("orchestrator.studio_generation")
script = importlib.import_module("orchestrator.studio.script")
records = importlib.import_module("orchestrator.studio.production_records")

MP4 = b"\x00\x00\x00 ftyp grok"


# ---------------------------------------------------------------------------
# Routing (pure)
# ---------------------------------------------------------------------------


def test_parse_routes_and_compare_mode() -> None:
    assert routing.parse_routes(None) == routing.DEFAULT_ROUTES
    table = routing.parse_routes("photoreal = XAI, bogus=gemini, dialogue=, nonsense, long=gemini")
    assert table["photoreal"] == "xai" and table["long"] == "gemini"
    assert table["dialogue"] == "gemini" and "bogus" not in table
    assert routing.compare_mode(" ALL ") == "all"
    assert routing.compare_mode("sample") == "sample"
    assert routing.compare_mode("sometimes") == "off" and routing.compare_mode(None) == "off"


def test_shot_type_and_specialist() -> None:
    vfx = {"id": "s1", "style": "photoreal", "vfx": True}
    assert routing.shot_type(vfx) == "vfx" and routing.specialist_for(vfx) == "STUDIO-20-VFX"
    assert routing.is_vfx({"style": "VFX"}) and routing.is_vfx({"metadata": {"vfx": True}})
    assert not routing.is_vfx({"style": "photoreal", "vfx": "yes"})
    assert routing.shot_type({"dialogue": "Hello", "duration_s": 12}) == "dialogue"
    assert routing.shot_type({"duration_s": 12, "style": "photoreal"}) == "long"
    # Ten seconds is the usual clip, so its look decides.
    assert routing.shot_type({"duration_s": 10, "style": "photoreal"}) == "photoreal"
    assert routing.shot_type({"duration_s": 4, "style": "Animation"}) == "animation"
    assert routing.shot_type({"duration_s": 4, "style": "watercolor"}) == "stylized"
    assert routing.specialist_for({"style": "animation"}) != "STUDIO-20-VFX"
    assert routing.specialist_name("STUDIO-20-VFX") != "STUDIO-20-VFX"
    assert routing.specialist_name("NOBODY") == "NOBODY"


def test_route_shot_prefers_the_table_and_falls_back() -> None:
    shot = {"id": "s1", "style": "animation", "duration_s": 4}
    route = routing.route_shot(shot, ["gemini", "xai"])
    assert route.provider == "xai" and route.alternate == "" and "animation" in route.reason
    compared = routing.route_shot(shot, ["gemini", "xai"], compare=True)
    assert compared.alternate == "gemini"
    alone = routing.route_shot(shot, ["gemini"], compare=True)
    assert alone.provider == "gemini" and alone.alternate == "" and "not configured" in alone.reason
    unrouted = routing.route_shot(shot, ["dry-run"], routes={"photoreal": "gemini"})
    assert unrouted.provider == "dry-run" and "no route" in unrouted.reason
    assert unrouted.to_dict()["shot_id"] == "s1"
    with pytest.raises(LookupError):
        routing.route_shot(shot, [])


def test_plan_routes_samples_the_first_shot_of_each_scene() -> None:
    plan = [
        {"id": "sc1", "shots": [{"id": "a", "style": "photoreal"}, {"id": "b"}]},
        {"id": "sc2", "shots": [{"id": "c", "dialogue": "Hi"}]},
        {"id": "sc3"},
    ]
    routed = routing.plan_routes(plan, ["gemini", "xai"], mode="sample")
    assert routed["a"].alternate == "xai" and routed["b"].alternate == ""
    assert routed["c"].alternate == "xai"
    assert all(
        r.alternate for r in routing.plan_routes(plan, ["gemini", "xai"], mode="all").values()
    )
    assert not any(r.alternate for r in routing.plan_routes(plan, ["gemini", "xai"]).values())
    assert routing.wants_comparison("off", first_in_scene=True) is False


def test_pick_winner_records_and_tallies() -> None:
    takes = [
        {
            "take_id": "t1",
            "take_number": 1,
            "status": "succeeded",
            "score": 7,
            "provider": "gemini",
            "model": "veo",
            "asset_id": "a1",
        },
        {
            "take_id": "t2",
            "take_number": 2,
            "status": "succeeded",
            "score": 7,
            "provider": "xai",
            "model": "grok",
            "asset_id": "a2",
        },
        {"take_id": "t3", "take_number": 3, "status": "failed", "score": 10},
        {"take_id": "t4", "take_number": 4, "status": "succeeded"},
    ]
    winner = routing.pick_winner(takes)
    assert winner["take_id"] == "t1"  # ties go to the earlier take
    takes[1]["score"] = 9
    winner = routing.pick_winner(takes)
    assert winner["take_id"] == "t2"
    assert routing.pick_winner([{"status": "succeeded"}]) is None
    record = routing.comparison_record(takes, winner, shot_type="vfx")
    assert record["winner_provider"] == "xai" and len(record["entries"]) == 3
    plan = [
        {
            "shots": [
                {"id": "s1", "metadata": {"model_comparison": record}},
                {"id": "s2", "metadata": {"model_comparison": {"winner_asset_id": None}}},
                {"id": "s3"},
            ]
        }
    ]
    assert routing.comparison_winners(plan) == {"s1": "a2"}
    found = routing.shot_comparisons(plan)
    assert [c["shot_id"] for c in found] == ["s1"]
    assert routing.tally_wins([*found, {"winner_provider": "xai", "winner_model": "grok"}]) == {
        "xai/grok": {"vfx": 1, "unknown": 1}
    }


def test_writer_asks_for_vfx_and_the_plan_keeps_it() -> None:
    brief = importlib.import_module("orchestrator.studio.brief")
    prompt = script.build_writer_prompt(
        brief.normalize_brief({"logline": "A dragon", "title": "T"})[0]
    )
    assert '"vfx": bool' in prompt
    scenes = records.parse_shot_plan(
        [
            {
                "id": "sc1",
                "title": "Open",
                "shots": [
                    {"id": "s1", "description": "A dragon", "duration_s": 5, "vfx": True},
                    {"id": "s2", "description": "A field", "duration_s": 5, "vfx": "yes"},
                ],
            }
        ]
    )
    shots = scenes[0].shots
    assert shots[0].vfx is True and shots[1].vfx is False
    rows = records.shot_rows("p", scenes)
    assert rows[0][-1] == {"vfx": True} and rows[1][-1] == {}


# ---------------------------------------------------------------------------
# Registry with several providers per kind
# ---------------------------------------------------------------------------


def _dry(name: str, kinds=frozenset({mp.MediaKind.VIDEO})) -> mp.DryRunProvider:
    return mp.DryRunProvider(name=name, kinds=kinds, cost_per_second_usd=1.0)


def test_registry_holds_several_providers_per_kind() -> None:
    registry = mp.MediaProviderRegistry()
    registry.register(_dry("gemini"))
    registry.register(_dry("xai"))
    assert registry.provider_names(mp.MediaKind.VIDEO) == ["gemini", "xai"]
    registry.register(_dry("xai"), default=True)
    assert registry.provider_names(mp.MediaKind.VIDEO) == ["xai", "gemini"]
    registry.register(_dry("xai"))  # re-registering replaces, it does not duplicate
    assert registry.provider_names(mp.MediaKind.VIDEO) == ["gemini", "xai"]
    assert registry.provider_for(mp.MediaKind.VIDEO).name == "gemini"
    assert registry.provider_for(mp.MediaKind.VIDEO, "xai").name == "xai"
    with pytest.raises(LookupError):
        registry.provider_for(mp.MediaKind.VIDEO, "sora")
    with pytest.raises(LookupError):
        registry.provider_for(mp.MediaKind.IMAGE)
    with pytest.raises(ValueError):
        registry.register(_dry("x"), kinds=[mp.MediaKind.IMAGE])
    request = mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="p", duration_s=2, provider="xai")
    assert registry.estimate(request) == 2.0
    assert asyncio.run(registry.generate(request)).provider == "xai"
    assert registry.providers_for(mp.MediaKind.IMAGE) == []


# ---------------------------------------------------------------------------
# Grok Imagine adapter (mocked HTTP)
# ---------------------------------------------------------------------------


def _xai(handler, **kwargs):
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return xai.XaiVideoProvider(
        api_key="xai-test",
        video_per_second=0.05,
        client_factory=factory,
        poll_seconds=0,
        **kwargs,
    )


def _video(**request):
    return mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="a lighthouse", **request)


def _flow(final: dict, *, polls: int = 1, seen: list | None = None):
    state = {"polls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.method == "POST":
            return httpx.Response(200, json={"request_id": "req-1"})
        if request.url.path.endswith("/videos/req-1"):
            state["polls"] += 1
            if state["polls"] < polls:
                return httpx.Response(200, json={"status": "pending"})
            return httpx.Response(200, json=final)
        return httpx.Response(200, content=MP4)

    return handler


DONE = {
    "status": "done",
    "model": "grok-imagine-video-1.5",
    "video": {"url": "https://files.example/v.mp4", "duration": 6, "respect_moderation": True},
    "usage": {"cost_in_usd_ticks": 3_000_000_000},
}


def test_xai_posts_polls_and_downloads(monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_XAI_BASE_URL", raising=False)
    monkeypatch.delenv("STUDIO_XAI_VIDEO_MODEL", raising=False)
    seen: list[httpx.Request] = []
    provider = _xai(_flow(DONE, polls=2, seen=seen))
    refs = [{"bytesBase64Encoded": "QUJD", "mimeType": "image/jpeg"}, {"other": 1}] + [
        {"bytesBase64Encoded": "WA=="}
    ] * 4
    result = asyncio.run(
        provider.generate(
            _video(
                duration_s=5.2,
                aspect_ratio="9:16",
                options={"reference_images": refs, "resolution": "1080p"},
            )
        )
    )
    body = json.loads(seen[0].content)
    assert (
        seen[0].url.host == "api.grok.com" and seen[0].headers["authorization"] == "Bearer xai-test"
    )
    assert body["duration"] == 6 and body["aspect_ratio"] == "9:16" and body["resolution"] == "720p"
    assert body["model"] == "grok-imagine-video-1.5"
    assert len(body["reference_images"]) == 3
    assert body["reference_images"][0]["url"] == "data:image/jpeg;base64,QUJD"
    assert result.content == MP4 and result.cost_usd == 0.3 and result.duration_s == 6
    assert (
        result.metadata["billed_by_provider"] is True and result.metadata["request_id"] == "req-1"
    )
    assert result.provider == "xai" and result.mime_type == "video/mp4"


def test_xai_passing_errors_do_not_lose_the_job() -> None:
    flow, seen, tries = _flow(DONE), [], {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.method)
        tries[request.url.path] = tries.get(request.url.path, 0) + 1
        if request.method == "GET" and tries[request.url.path] == 1:
            return httpx.Response(429)
        if request.method == "GET" and tries[request.url.path] == 2:
            raise httpx.ReadError("dropped")
        return flow(request)

    assert asyncio.run(_xai(handler).generate(_video(duration_s=6))).content == MP4
    assert seen.count("POST") == 1


def test_xai_prices_the_size_it_films() -> None:
    provider = xai.XaiVideoProvider(api_key="k", video_per_second=0.25, video_720p_per_second=0.14)
    refs = {"reference_images": [{"bytesBase64Encoded": "WA=="}]}
    assert provider.estimate_cost(_video(duration_s=10)) == 2.5
    # Grok Imagine stops at 720p when it is given reference images.
    assert provider.estimate_cost(_video(duration_s=10, options=refs)) == 1.4


def test_xai_defaults_and_estimate(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_XAI_BASE_URL", "https://xai.example/v2/")
    monkeypatch.setenv("STUDIO_XAI_VIDEO_MODEL", "grok-imagine-video-1.5-lite")
    seen: list[httpx.Request] = []
    final = {**DONE, "usage": {}, "model": None}
    provider = _xai(_flow(final, seen=seen))
    result = asyncio.run(
        provider.generate(_video(duration_s=40, aspect_ratio="7:5", options={"resolution": "4k"}))
    )
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://xai.example/v2/videos/generations"
    assert (
        body["duration"] == 15 and body["aspect_ratio"] == "16:9" and body["resolution"] == "1080p"
    )
    assert "reference_images" not in body
    assert result.model == "grok-imagine-video-1.5-lite"
    assert result.cost_usd == provider.estimate_cost(_video(duration_s=40)) == 0.75
    assert result.metadata["billed_by_provider"] is False
    assert xai.clip_seconds(None) == 8 and xai.clip_seconds(0.2) == 1
    with pytest.raises(ValueError):
        xai.XaiVideoProvider(api_key="", video_per_second=0.1)
    with pytest.raises(ValueError):
        asyncio.run(provider.generate(mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="x")))


@pytest.mark.parametrize(
    ("final", "error"),
    [
        (
            {"status": "failed", "error": {"code": "permission_denied", "message": "no"}},
            mp.ProviderRefusal,
        ),
        (
            {
                "status": "failed",
                "error": {"code": "internal_error", "message": "blocked by policy"},
            },
            mp.ProviderRefusal,
        ),
        (
            {"status": "failed", "error": {"code": "service_unavailable", "message": "busy"}},
            mp.ProviderError,
        ),
        ({"status": "failed"}, mp.ProviderError),
        (
            {**DONE, "video": {"url": "https://files.example/v.mp4", "respect_moderation": False}},
            mp.ProviderRefusal,
        ),
        ({**DONE, "video": {}}, mp.ProviderRefusal),
    ],
)
def test_xai_job_failures(final, error) -> None:
    with pytest.raises(error):
        asyncio.run(_xai(_flow(final)).generate(_video()))


def test_xai_times_out_and_http_errors() -> None:
    with pytest.raises(mp.ProviderError, match="did not finish"):
        asyncio.run(_xai(_flow(DONE, polls=10), max_polls=2).generate(_video()))

    def answer(status: int, text: str, *, on: str = "POST"):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == on:
                return httpx.Response(status, text=text)
            return _flow(DONE)(request)

        return handler

    with pytest.raises(mp.ProviderRefusal):
        asyncio.run(_xai(answer(400, "prompt violates the usage policy")).generate(_video()))
    with pytest.raises(mp.ProviderError, match="429"):
        asyncio.run(_xai(answer(429, "slow down")).generate(_video()))
    with pytest.raises(mp.ProviderError, match="request id"):
        asyncio.run(_xai(lambda r: httpx.Response(200, json={})).generate(_video()))

    def bad_download(request: httpx.Request) -> httpx.Response:
        if request.url.host == "files.example":
            return httpx.Response(404)
        return _flow(DONE)(request)

    with pytest.raises(mp.ProviderError, match="download answered 404"):
        asyncio.run(_xai(bad_download).generate(_video()))

    def broken(where: str):
        def handler(request: httpx.Request) -> httpx.Response:
            if where in str(request.url) and (where != "/videos/" or request.method == "GET"):
                raise httpx.ConnectError("down", request=request)
            return _flow(DONE)(request)

        return handler

    for where, words in (
        ("generations", "request failed"),
        ("req-1", "poll failed"),
        ("files.example", "download failed"),
    ):
        with pytest.raises(mp.ProviderError, match=words):
            asyncio.run(_xai(broken(where)).generate(_video()))


# ---------------------------------------------------------------------------
# Wiring: registry_for, the Settings snapshot and the terms
# ---------------------------------------------------------------------------


def test_registry_for_adds_xai_with_a_key(monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_MEDIA_PROVIDER", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert gen.registry_for({"gemini_api_key": "g"}).provider_names(mp.MediaKind.VIDEO) == [
        "gemini"
    ]
    both = gen.registry_for({"gemini_api_key": "g", "xai_api_key": "x"})
    assert both.provider_names(mp.MediaKind.VIDEO) == ["gemini", "xai"]
    assert both.provider_names(mp.MediaKind.IMAGE) == ["gemini"]
    monkeypatch.setenv("XAI_API_KEY", "env-x")
    assert gen.xai_key({}) == "env-x" and gen.xai_key({"xai_api_key": "v"}) == "v"


def test_snapshot_lists_video_providers_and_routes(monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_MEDIA_PROVIDER", raising=False)
    monkeypatch.setenv("XAI_API_KEY", "env-x")
    monkeypatch.setenv("STUDIO_VIDEO_ROUTES", "photoreal=xai")
    monkeypatch.setenv("STUDIO_COMPARE_TAKES", "sample")
    snap = gen.providers_snapshot()
    names = [p["provider"] for p in snap["video_providers"]]
    assert (
        names == ["gemini", "xai", "seedance"]
        and snap["video_providers"][1]["key_in_environment"] is True
    )
    assert snap["video_routes"]["photoreal"] == "xai" and snap["compare_takes"] == "sample"
    assert snap["rates"]["xai_video_per_second"] > 0
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    assert [p["provider"] for p in gen.providers_snapshot()["video_providers"]] == ["dry-run"]
    terms = providers.PROVIDER_TERMS["xai"]
    assert (
        terms["terms_url"].startswith("https://x.ai/") and "human-made" in terms["commercial_use"]
    )


def test_a_grok_order_without_an_answer_is_charged() -> None:
    def ask(error: type[httpx.HTTPError]):
        def handler(_req):
            raise error("gone")

        provider = xai.XaiVideoProvider(
            api_key="k",
            video_per_second=0.25,
            client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        request = mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="boat", duration_s=6)
        with pytest.raises(mp.ProviderError) as info:
            asyncio.run(provider.generate(request))
        return info.value

    lost = ask(httpx.ReadTimeout)
    assert isinstance(lost, mp.ProviderCharged) and lost.cost_usd == pytest.approx(1.5)
    assert not isinstance(ask(httpx.ConnectError), mp.ProviderCharged)
