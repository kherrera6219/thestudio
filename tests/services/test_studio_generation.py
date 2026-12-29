"""theStudio build-out PR 5: Gemini media adapters, prompt rights checks, refusals, storage."""

from __future__ import annotations

import asyncio
import base64
import importlib
import io
import json
import os
import sys
import wave
from datetime import date
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

mp = importlib.import_module("orchestrator.studio.media_providers")
gemini = importlib.import_module("orchestrator.studio.providers.gemini")
providers = importlib.import_module("orchestrator.studio.providers")
gen = importlib.import_module("orchestrator.studio_generation")
intake = importlib.import_module("orchestrator.studio_intake")
llm = importlib.import_module("orchestrator.llm_delegation")
object_store = importlib.import_module("orchestrator.object_store")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401

RATES = intake.studio_rates()
PNG = b"\x89PNG fake"
MP4 = b"\x00\x00\x00 ftyp fake"


def _factory(handler):
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return factory


def _provider(kind, handler, **kwargs):
    return gemini.GeminiMediaProvider(
        kind,
        api_key="test-key",
        rates=RATES,
        client_factory=_factory(handler),
        poll_seconds=0,
        **kwargs,
    )


def _run(provider, **request):
    return asyncio.run(provider.generate(mp.MediaRequest(kind=provider.kind, **request)))


# ---------------------------------------------------------------------------
# Gemini adapters (mocked HTTP)
# ---------------------------------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _wav(seconds: float = 1.0) -> bytes:
    return gemini.pcm_to_wav(b"\x00\x01" * int(24000 * seconds))


def _answer(*content: dict) -> dict:
    """An Interactions API reply whose model output is ``content``."""
    return {
        "status": "completed",
        "steps": [{"type": "user_input"}, {"type": "model_output", "content": list(content)}],
    }


def _recording(answer: dict, seen: dict):
    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers["x-goog-api-key"]
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=answer)

    return handler


def test_image_request_and_result() -> None:
    seen: dict = {}
    draft = {"type": "image", "data": _b64(b"draft"), "mime_type": "image/jpeg"}
    final = {"type": "image", "data": _b64(PNG), "mime_type": "image/png"}
    handler = _recording(_answer({"type": "text", "text": "ok"}, draft, final), seen)
    result = _run(
        _provider(mp.MediaKind.IMAGE, handler),
        prompt="a paper boat",
        aspect_ratio="9:16",
        options={"reference_images": [{"bytesBase64Encoded": "AA==", "mimeType": "image/webp"}]},
    )
    assert seen["url"].endswith("/v1beta/interactions") and seen["key"] == "test-key"
    body = seen["body"]
    assert body["model"] == "gemini-nano-banana-2.1" and body["store"] is False
    assert body["response_format"]["aspect_ratio"] == "9:16"
    assert body["input"] == [
        {"type": "text", "text": "a paper boat"},
        {"type": "image", "mime_type": "image/webp", "data": "AA=="},
    ]
    assert result.content == PNG and result.mime_type == "image/png"
    assert result.cost_usd == pytest.approx(RATES.image_per_item)
    assert result.asset_uri == "" and result.provider == "gemini"


@pytest.mark.parametrize("kind", [mp.MediaKind.IMAGE, mp.MediaKind.VIDEO, mp.MediaKind.VOICE])
@pytest.mark.parametrize(
    ("answer", "error", "match"),
    [
        (_answer({"type": "text", "text": "I can't make that."}), mp.ProviderRefusal, "can't"),
        ({}, mp.ProviderRefusal, "returned no"),
        ({"error": {"message": "blocked by safety filters"}}, mp.ProviderRefusal, "safety"),
        ({"status": "failed", "error": {"message": "internal"}}, mp.ProviderError, "internal"),
    ],
)
def test_answers_without_media(kind, answer, error, match) -> None:
    provider = _provider(kind, lambda _r: httpx.Response(200, json=answer))
    with pytest.raises(error, match=match):
        _run(provider, prompt="x")


def test_http_errors_split_refusals_from_failures() -> None:
    def blocked(_req):
        return httpx.Response(400, text="Request blocked by safety policy")

    with pytest.raises(mp.ProviderRefusal):
        _run(_provider(mp.MediaKind.IMAGE, blocked), prompt="x")

    def quota(_req):
        return httpx.Response(429, text="quota")

    with pytest.raises(mp.ProviderError, match="429"):
        _run(_provider(mp.MediaKind.IMAGE, quota), prompt="x")

    def gone(_req):
        return httpx.Response(404, text="not found")

    with pytest.raises(mp.ProviderError, match=r"does not offer .*STUDIO_GEMINI_IMAGE_MODEL"):
        _run(_provider(mp.MediaKind.IMAGE, gone), prompt="x")

    def broken(_req):
        raise httpx.ConnectError("down")

    with pytest.raises(mp.ProviderError, match="request failed") as info:
        _run(_provider(mp.MediaKind.IMAGE, broken), prompt="x")
    assert not isinstance(info.value, mp.ProviderCharged)

    def silent(_req):
        raise httpx.ReadTimeout("slow")

    # The request went out, so Google may have made and billed the clip.
    with pytest.raises(mp.ProviderCharged) as charged:
        _run(_provider(mp.MediaKind.VIDEO, silent), prompt="x", duration_s=6)
    assert charged.value.cost_usd == pytest.approx(6 * RATES.video_per_second)


FILE_URI = "https://generativelanguage.googleapis.com/v1beta/files/abc-1:download?alt=media"


def _video_handler(calls: list, *, uri: str = FILE_URI, states=("PROCESSING", "ACTIVE")):
    left = list(states)

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        if req.method == "POST":
            return httpx.Response(200, json=_answer({"type": "video", "uri": uri}))
        assert req.url.host == "generativelanguage.googleapis.com"
        if req.url.path.endswith("/files/abc-1"):
            return httpx.Response(200, json={"state": left.pop(0) if len(left) > 1 else left[0]})
        if req.url.path.endswith("/files/abc-1:download"):
            return httpx.Response(200, content=MP4)
        return httpx.Response(404)

    return handler


def test_video_is_made_in_1080p_and_downloaded() -> None:
    calls: list = []
    provider = _provider(mp.MediaKind.VIDEO, _video_handler(calls))
    result = _run(provider, prompt="boat", duration_s=4.2, aspect_ratio="9:16")
    body = json.loads(calls[0].content)
    assert body["model"] == provider.model == "gemini-omni-1.2-flash"
    assert body["response_format"] == {
        "type": "video",
        "duration": "5s",
        "aspect_ratio": "9:16",
        "resolution": "1080p",
        "delivery": "uri",
    }
    assert "generation_config" not in body and body["input"] == [{"type": "text", "text": "boat"}]
    assert len(calls) == 4  # asked, waited once, ready, downloaded
    assert result.content == MP4 and result.duration_s == 5.0
    assert result.metadata["resolution"] == "1080p"
    assert result.cost_usd == pytest.approx(5 * RATES.video_per_second)


def test_only_a_video_request_is_stored_and_it_is_deleted_afterwards() -> None:
    """Google refuses ``delivery: uri`` with ``store: false`` (seen with a real key)."""

    def google(calls: list, delete_status: int = 200):
        films = _video_handler(calls)

        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "DELETE":
                calls.append(req)
                return httpx.Response(delete_status)
            if req.method == "POST" and not json.loads(req.content)["store"]:
                said = "store=true is required when response format has video delivery set to URI."
                return httpx.Response(400, json={"error": {"message": said}})
            answer = films(req)
            if req.method == "POST":
                return httpx.Response(200, json={**json.loads(answer.content), "id": "int-1"})
            return answer

        return handler

    for status in (200, 501):  # a failed delete does not lose the clip
        calls: list = []
        result = _run(
            _provider(mp.MediaKind.VIDEO, google(calls, status)), prompt="x", duration_s=4
        )
        assert result.content == MP4
        assert calls[-1].method == "DELETE" and calls[-1].url.path.endswith("/interactions/int-1")

    with pytest.raises(mp.ProviderRejected) as refused:
        _run(_provider(mp.MediaKind.IMAGE, google([])), prompt="x")
    assert str(refused.value).startswith("Gemini answered 400: store=true is required")


@pytest.mark.parametrize(("status", "again"), [(400, False), (403, False), (429, True)])
def test_an_order_that_is_not_accepted_is_known_from_one_to_try_again(status, again) -> None:
    provider = _provider(mp.MediaKind.VIDEO, lambda _r: httpx.Response(status, text="no"))
    with pytest.raises(mp.ProviderNotCharged) as info:
        _run(provider, prompt="x", duration_s=4)
    assert isinstance(info.value, mp.ProviderRejected) is not again


def test_video_references_are_named_in_the_prompt() -> None:
    calls: list = []
    refs = [
        {"bytesBase64Encoded": "AA==", "mimeType": "image/png", "subject": "character:pip"},
        {"bytesBase64Encoded": "BB=="},
    ]
    _run(
        _provider(mp.MediaKind.VIDEO, _video_handler(calls)),
        prompt="boat",
        duration_s=4,
        options={"reference_images": refs},
    )
    body = json.loads(calls[0].content)
    assert body["generation_config"]["video_config"]["task"] == "reference_to_video"
    assert [p["type"] for p in body["input"]] == ["image", "image", "text"]
    assert "<IMAGE_REF_0> shows only the character pip." in body["input"][2]["text"]
    assert "<IMAGE_REF_1> shows a character or place" in body["input"][2]["text"]
    assert body["response_format"]["duration"] == "4s"


def test_video_inline_and_other_sizes() -> None:
    inline = _answer({"type": "video", "data": _b64(MP4)})
    provider = _provider(mp.MediaKind.VIDEO, lambda _r: httpx.Response(200, json=inline))
    assert _run(provider, prompt="x", options={"resolution": "720p"}).content == MP4

    def cost(resolution: str) -> float:
        return provider.estimate_cost(
            mp.MediaRequest(
                kind=mp.MediaKind.VIDEO,
                prompt="x",
                duration_s=10,
                options={"resolution": resolution},
            )
        )

    assert cost("720p") < cost("1080p") < cost("4k")
    assert cost("4k") == pytest.approx(2 * cost("1080p"))
    assert cost("8k") == cost("1080p")


@pytest.mark.parametrize(
    "handler",
    [
        _video_handler([], states=("FAILED",)),
        _video_handler([], states=("PROCESSING",)),
        _video_handler([], uri="https://files.example/video.mp4"),
        _video_handler([], uri="https://files.example/files/other"),
    ],
    ids=["failed", "never ready", "no file name", "missing file"],
)
def test_a_finished_video_that_cannot_be_fetched_is_charged(handler) -> None:
    # The mock also fails if anything but Google is asked for the file.
    with pytest.raises(mp.ProviderCharged) as info:
        _run(_provider(mp.MediaKind.VIDEO, handler, max_polls=2), prompt="x", duration_s=8)
    assert info.value.cost_usd == pytest.approx(8 * RATES.video_per_second)


def _stumbling(handler, failures: int):
    """``handler``, with every GET first failing ``failures`` times, in turn by 503 and network."""
    tries: dict = {}

    def stumble(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            tries[req.url.path] = tries.get(req.url.path, 0) + 1
            if tries[req.url.path] <= failures:
                if tries[req.url.path] % 2:
                    return httpx.Response(503)
                raise httpx.ConnectError("dropped")
        return handler(req)

    return stumble


def test_a_passing_error_does_not_lose_a_paid_video() -> None:
    calls: list = []
    handler = _stumbling(_video_handler(calls), 2)
    result = _run(_provider(mp.MediaKind.VIDEO, handler), prompt="x", duration_s=5)
    assert result.content == MP4 and sum(r.method == "POST" for r in calls) == 1
    with pytest.raises(mp.ProviderCharged):
        _run(_provider(mp.MediaKind.VIDEO, _stumbling(_video_handler([]), 99)), prompt="x")


def test_voice_speaks_the_text_and_takes_the_style_apart() -> None:
    seen: dict = {}
    handler = _recording(_answer({"type": "audio", "data": _b64(_wav())}), seen)
    result = _run(
        _provider(mp.MediaKind.VOICE, handler),
        prompt="Hello",
        duration_s=1,
        options={"voice": "Puck", "delivery": "warm and slow"},
    )
    body = seen["body"]
    assert body["model"] == "gemini-3.8-flash-tts"
    assert body["generation_config"] == {"speech_config": [{"voice": "Puck"}]}
    assert body["input"][0]["content"] == [
        {
            "type": "text",
            "text": "Hello",
            "annotations": [{"type": "speech_metadata", "style": "warm and slow"}],
        }
    ]
    assert result.mime_type == "audio/wav" and result.duration_s == 1.0


def test_voice_wraps_raw_pcm_and_reads_the_length() -> None:
    pcm = _answer({"type": "audio", "data": _b64(b"\x00\x01" * 48000)})
    result = _run(
        _provider(mp.MediaKind.VOICE, lambda _r: httpx.Response(200, json=pcm)), prompt="Hi"
    )
    assert result.duration_s == 2.0
    with wave.open(io.BytesIO(result.content)) as wav:
        assert wav.getframerate() == 24000 and wav.getnframes() == 48000


def test_lyria_reads_audio_step() -> None:
    seen: dict = {}
    answer = _answer(
        {"type": "text", "text": "structure"}, {"type": "audio", "data": _b64(b"RIFFwav")}
    )
    result = _run(
        _provider(mp.MediaKind.MUSIC, _recording(answer, seen)),
        prompt="gentle piano",
        duration_s=60,
    )
    assert seen["body"]["model"] == "lyria-3.5"
    assert seen["body"]["response_format"] == {"type": "audio"}
    assert "about 60 seconds" in seen["body"]["input"]
    assert result.content == b"RIFFwav" and result.mime_type == "audio/wav"
    assert result.cost_usd == pytest.approx(RATES.music_per_item)  # one price per piece


def test_a_retired_model_is_reported_and_never_called(monkeypatch) -> None:
    assert gemini.model_warnings() == []
    assert not any(gemini.retired_on(model) for model in gemini.DEFAULT_MODELS.values())
    assert gemini.retired_on("veo-3.1-generate-preview", date(2026, 10, 21)) is None
    monkeypatch.setenv("STUDIO_GEMINI_VIDEO_MODEL", "veo-3.1-fast-generate-preview")
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "gemini")
    warning = gen.providers_snapshot()["model_warnings"][0]
    assert "2026-10-22" in warning and "gemini-omni-1.2-flash" in warning
    calls: list = []
    with pytest.raises(mp.ProviderError, match="shut down"):
        _run(_provider(mp.MediaKind.VIDEO, _video_handler(calls)), prompt="x")
    assert calls == []


def test_adapter_guards_and_config(monkeypatch) -> None:
    with pytest.raises(ValueError):
        gemini.GeminiMediaProvider(mp.MediaKind.SFX, api_key="k", rates=RATES)
    with pytest.raises(ValueError):
        gemini.GeminiMediaProvider(mp.MediaKind.IMAGE, api_key="", rates=RATES)
    provider = _provider(mp.MediaKind.IMAGE, lambda _r: httpx.Response(500))
    with pytest.raises(ValueError):
        asyncio.run(provider.generate(mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="x")))
    monkeypatch.setenv("STUDIO_GEMINI_VIDEO_MODEL", "gemini-omni-2")
    assert gemini.model_for(mp.MediaKind.VIDEO) == "gemini-omni-2"
    registry = gemini.gemini_registry("k", RATES)
    assert [k.value for k in registry.configured_kinds()] == ["image", "music", "video", "voice"]


# ---------------------------------------------------------------------------
# Review, refusal rewrite and escalation
# ---------------------------------------------------------------------------


class _Scripted:
    """A provider that refuses a set number of times, then succeeds."""

    name = "gemini"
    model = "test"
    kinds = frozenset(mp.MediaKind)

    def __init__(self, refusals: int) -> None:
        self.refusals = refusals
        self.prompts: list[str] = []

    def estimate_cost(self, _request) -> float:
        return 0.04

    async def generate(self, request):
        self.prompts.append(request.prompt)
        if len(self.prompts) <= self.refusals:
            raise mp.ProviderRefusal("blocked by safety")
        return mp.MediaResult(
            request.kind,
            "gemini",
            "test",
            "",
            None,
            0.04,
            {"a": 1},
            content=PNG,
            mime_type="image/png",
        )


def _registry(provider):
    registry = mp.MediaProviderRegistry()
    registry.register(provider)
    return registry


def _llm(answers_by_agent):
    calls = []

    async def fake(**kwargs):
        calls.append(kwargs["agent_id"])
        answer = answers_by_agent.get(kwargs["agent_id"])
        if isinstance(answer, list):
            answer = answer.pop(0) if answer else None
        return answer, "gemini", "gemini-test", "route"

    return fake, calls


def test_clean_prompt_generates(monkeypatch) -> None:
    fake, calls = _llm({"STUDIO-30-LEGAL": {"flags": []}})
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    provider = _Scripted(0)
    out = asyncio.run(
        gen.generate(_registry(provider), mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="a boat"))
    )
    assert not out.rewritten and out.rights_reviews[0]["clear"]
    assert calls == ["STUDIO-30-LEGAL"]


def test_legal_reads_how_a_line_is_spoken(monkeypatch) -> None:
    prompts = []

    async def fake(**kwargs):
        prompts.append(kwargs["prompt"])
        return {"flags": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    provider = _Scripted(0)
    request = mp.MediaRequest(
        kind=mp.MediaKind.VOICE, prompt="Hello", options={"delivery": "like a pirate"}
    )
    asyncio.run(gen.generate(_registry(provider), request))
    assert "like a pirate. Hello" in prompts[0] and provider.prompts == ["Hello"]


def test_flagged_prompt_is_blocked(monkeypatch) -> None:
    fake, _ = _llm({"STUDIO-30-LEGAL": {"flags": [{"kind": "real_person", "name": "X"}]}})
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    provider = _Scripted(0)
    with pytest.raises(gen.GenerationBlocked):
        asyncio.run(
            gen.generate(_registry(provider), mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="x"))
        )
    assert provider.prompts == []
    # The phrase screen blocks even with no model.
    monkeypatch.setattr(llm, "_call_with_agent_system", _llm({})[0])
    with pytest.raises(gen.GenerationBlocked):
        asyncio.run(
            gen.generate(
                _registry(provider),
                mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="a celebrity waves"),
            )
        )


def test_refusal_is_rewritten_once(monkeypatch) -> None:
    fake, calls = _llm(
        {
            "STUDIO-30-LEGAL": {"flags": []},
            "STUDIO-14-DP": {"prompt": "a calmer paper boat scene"},
        }
    )
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    provider = _Scripted(1)
    out = asyncio.run(
        gen.generate(_registry(provider), mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="boat"))
    )
    assert out.rewritten and out.final_prompt == "a calmer paper boat scene"
    assert provider.prompts == ["boat", "a calmer paper boat scene"]
    assert out.refusals == ["blocked by safety"] and len(out.rights_reviews) == 2
    assert calls == ["STUDIO-30-LEGAL", "STUDIO-14-DP", "STUDIO-30-LEGAL"]
    meta = gen.asset_metadata(out)
    assert meta["rewritten"] and meta["terms_url"].startswith("https://")


def test_second_refusal_escalates(monkeypatch) -> None:
    fake, _ = _llm({"STUDIO-30-LEGAL": {"flags": []}, "STUDIO-14-DP": {"prompt": "softer"}})
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    with pytest.raises(gen.GenerationEscalated) as info:
        asyncio.run(
            gen.generate(
                _registry(_Scripted(2)), mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="boat")
            )
        )
    assert info.value.prompts == ["boat", "softer"] and len(info.value.reasons) == 2


def test_no_rewrite_escalates_and_flagged_rewrite_blocks(monkeypatch) -> None:
    fake, _ = _llm({"STUDIO-30-LEGAL": {"flags": []}, "STUDIO-14-DP": {"prompt": "boat"}})
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    with pytest.raises(gen.GenerationEscalated):
        asyncio.run(
            gen.generate(
                _registry(_Scripted(1)), mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="boat")
            )
        )
    gen.rights_memory.forget()
    fake, _ = _llm(
        {
            "STUDIO-30-LEGAL": [{"flags": []}, {"flags": [{"kind": "brand", "name": "Acme"}]}],
            "STUDIO-14-DP": {"prompt": "an Acme boat"},
        }
    )
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    with pytest.raises(gen.GenerationBlocked):
        asyncio.run(
            gen.generate(
                _registry(_Scripted(1)), mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="boat")
            )
        )


def test_registry_selection_and_snapshot(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("STUDIO_MEDIA_PROVIDER", raising=False)
    with pytest.raises(LookupError):
        gen.registry_for({})
    assert gen.registry_for({"gemini_api_key": "k"}).configured_kinds()
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "nonsense")
    assert gen.provider_name() == "gemini"
    snap = gen.providers_snapshot()
    assert snap["models"]["video"].startswith("gemini-omni") and snap["unconfigured_kinds"] == [
        "sfx"
    ]
    assert snap["terms"]["terms_url"] and snap["key_in_environment"] is False
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    assert gen.registry_for({}).configured_kinds()
    assert gen.providers_snapshot()["terms"]["label"].startswith("Dry run")
    assert "gemini" in providers.PROVIDER_TERMS


def test_store_puts_bytes_in_object_storage(monkeypatch) -> None:
    seen = {}

    def fake_put(settings, key, body, content_type, metadata):
        seen.update(key=key, body=body, content_type=content_type, metadata=metadata)
        return {"bucket": "studio", "key": key, "etag": "e", "url": "http://x"}

    monkeypatch.setattr(object_store, "put_object", fake_put)
    result = mp.MediaResult(
        mp.MediaKind.VIDEO, "gemini", "veo", "", 6.0, 0.72, content=MP4, mime_type="video/mp4"
    )
    stored = gen.store(object(), "prod-1", result)
    assert seen["key"].startswith("productions/prod-1/video/") and seen["key"].endswith(".mp4")
    assert stored["uri"] == f"s3://studio/{seen['key']}" and stored["digest"].startswith("sha256:")
    dry = mp.MediaResult(mp.MediaKind.IMAGE, "dry-run", "p", "dryrun://image/a.png", None, 0)
    assert gen.store(object(), "p", dry) == {
        "uri": "dryrun://image/a.png",
        "digest": None,
        "bytes": 0,
    }
    assert gen.object_key("p", "x", "ab" * 20, "text/odd").endswith(".bin")


# ---------------------------------------------------------------------------
# Routes against real PostgreSQL (dry-run provider)
# ---------------------------------------------------------------------------


def _locked(client, monkeypatch, cap: float = 40) -> str:
    pid = client.post(
        "/internal/productions",
        json={"title": "Paper Boat", "brief": {**GOOD_BRIEF, "platforms": ["tiktok"]}},
    ).json()["production_id"]
    fake, _ = _llm({"STUDIO-30-LEGAL": {"flags": []}})
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    client.post(f"/internal/productions/{pid}/rights-review", json={})
    assert (
        client.post(
            f"/internal/productions/{pid}/lock-brief", json={"cost_cap_usd": cap}
        ).status_code
        == 200
    )
    return pid


def test_generate_route_records_an_asset(client, db, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    assert client.get("/internal/studio/providers").json()["provider"] == "dry-run"
    draft = client.post("/internal/productions", json={"title": "D"}).json()["production_id"]
    assert (
        client.post(
            f"/internal/productions/{draft}/generate", json={"kind": "image", "prompt": "x"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/internal/productions/missing/generate", json={"kind": "image", "prompt": "x"}
        ).status_code
        == 404
    )
    pid = _locked(client, monkeypatch)
    made = client.post(
        f"/internal/productions/{pid}/generate",
        json={
            "kind": "voice",
            "prompt": "Hello there",
            "duration_s": 3,
            "voice": "Puck",
            "resolution": "720p",
            "role": "dialogue",
        },
    )
    assert made.status_code == 201, made.text
    asset = made.json()
    assert asset["provider"] == "dry-run" and asset["uri"].startswith("dryrun://voice/")
    assert asset["metadata"]["rights_reviews"][0]["clear"]
    flagged = client.post(
        f"/internal/productions/{pid}/generate",
        json={"kind": "image", "prompt": "a celebrity smiles"},
    )
    assert flagged.status_code == 409 and flagged.json()["detail"]["status"] == "rights_blocked"


def test_generate_route_maps_provider_failures(client, db, monkeypatch) -> None:
    pid = _locked(client, monkeypatch)
    monkeypatch.delenv("STUDIO_MEDIA_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    no_key = client.post(
        f"/internal/productions/{pid}/generate", json={"kind": "image", "prompt": "boat"}
    )
    assert no_key.status_code == 503

    monkeypatch.setattr(gen, "registry_for", lambda _v: _registry(_Scripted(5)))
    fake, _ = _llm({"STUDIO-30-LEGAL": {"flags": []}, "STUDIO-14-DP": {"prompt": "softer"}})
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    escalated = client.post(
        f"/internal/productions/{pid}/generate", json={"kind": "image", "prompt": "boat"}
    )
    assert escalated.status_code == 422 and escalated.json()["detail"]["status"] == "escalated"

    class _Broken(_Scripted):
        async def generate(self, request):
            raise mp.ProviderError("quota")

    monkeypatch.setattr(gen, "registry_for", lambda _v: _registry(_Broken(0)))
    assert (
        client.post(
            f"/internal/productions/{pid}/generate", json={"kind": "image", "prompt": "boat"}
        ).status_code
        == 502
    )

    def no_storage(*_a, **_k):
        raise RuntimeError("object storage is disabled")

    monkeypatch.setattr(gen, "registry_for", lambda _v: _registry(_Scripted(0)))
    monkeypatch.setattr(object_store, "put_object", no_storage)
    assert (
        client.post(
            f"/internal/productions/{pid}/generate", json={"kind": "image", "prompt": "boat"}
        ).status_code
        == 503
    )

    class _Pricey(_Scripted):
        def estimate_cost(self, _request) -> float:
            return 1000.0

    monkeypatch.setattr(gen, "registry_for", lambda _v: _registry(_Pricey(0)))
    over = client.post(
        f"/internal/productions/{pid}/generate", json={"kind": "image", "prompt": "boat"}
    )
    assert over.status_code == 409


def test_storyboard_generation(client, db, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    pid = _locked(client, monkeypatch)
    assert (
        client.post(f"/internal/productions/{pid}/storyboard/generate", json={}).status_code == 409
    )
    script = {
        "scenes": [
            {
                "title": "One",
                "shots": [
                    {
                        "description": f"Pip shot {i}",
                        "duration_s": 7.5,
                        "style": "animation",
                        "characters": ["Pip"],
                    }
                    for i in range(12)
                ],
            }
        ]
    }

    async def fake(**kwargs):
        answers = {"STUDIO-03-HEAD-WRITER": script, "STUDIO-04-SCRIPT-EDITOR": {"approved": True}}
        return answers.get(kwargs["agent_id"], {"flags": []}), "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    assert client.post(f"/internal/productions/{pid}/script", json={}).json()["status"] == "ready"
    first = client.post(
        f"/internal/productions/{pid}/storyboard/generate", json={"limit": 5}
    ).json()
    assert first["generated"] == 5 and first["remaining"] == 7
    rest = client.post(f"/internal/productions/{pid}/storyboard/generate", json={}).json()
    assert rest["generated"] == 7 and rest["remaining"] == 0
    assets = client.get(f"/internal/productions/{pid}/assets").json()
    items = assets if isinstance(assets, list) else assets.get("assets", [])
    assert sum(1 for a in items if a["role"] == "storyboard") == 12


def test_storyboard_generation_records_failures(client, db, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    pid = _locked(client, monkeypatch)
    script = {
        "scenes": [
            {
                "title": "One",
                "shots": [
                    {
                        "description": "Pip shot zero" if i == 0 else f"Pip sails {i}",
                        "duration_s": 7.5,
                    }
                    for i in range(12)
                ],
            }
        ]
    }

    async def fake(**kwargs):
        answers = {"STUDIO-03-HEAD-WRITER": script, "STUDIO-04-SCRIPT-EDITOR": {"approved": True}}
        return answers.get(kwargs["agent_id"], {"flags": []}), "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    assert client.post(f"/internal/productions/{pid}/script", json={}).json()["status"] == "ready"
    # The prompt screen flags one frame; that frame fails and the run carries on.
    monkeypatch.setattr(
        gen, "screen_text_for_rights", lambda text, subject: ["flag"] if "shot zero" in text else []
    )
    board = client.post(f"/internal/productions/{pid}/storyboard/generate", json={}).json()
    assert board["generated"] == 11 and board["failed"][0]["status"] == 409
    assert board["storyboard"][0]["status"] == "failed" and board["remaining"] == 1
    # A second call tries the failed frame again and leaves the others alone.
    monkeypatch.setattr(gen, "screen_text_for_rights", lambda text, subject: [])
    again = client.post(f"/internal/productions/{pid}/storyboard/generate", json={}).json()
    assert again["generated"] == 1 and again["remaining"] == 0
    assert again["storyboard"][0]["status"] == "generated" and "error" not in again["storyboard"][0]


@pytest.mark.skipif(
    not (os.getenv("STUDIO_LIVE_MEDIA_TESTS") == "1" and os.getenv("GEMINI_API_KEY")),
    reason="live media test: set STUDIO_LIVE_MEDIA_TESTS=1 and GEMINI_API_KEY",
)
@pytest.mark.parametrize("kind", ["image", "voice", "music", "video"])
def test_live_gemini_adapter_generates_a_real_asset(kind: str) -> None:
    provider = gemini.GeminiMediaProvider(
        mp.MediaKind(kind), api_key=os.environ["GEMINI_API_KEY"], rates=RATES
    )
    prompts = {
        "image": "A folded paper boat on a rain-soaked street at dusk, watercolor style",
        "voice": "Every boat finds its way home.",
        "music": "A gentle, hopeful piano cue for a short film",
        "video": "A folded paper boat drifts down a flooded street at dusk, animated",
    }
    result = asyncio.run(
        provider.generate(
            mp.MediaRequest(
                kind=mp.MediaKind(kind),
                prompt=prompts[kind],
                duration_s=4 if kind == "video" else 10,
            )
        )
    )
    assert result.content and len(result.content) > 1000
    assert result.cost_usd > 0
