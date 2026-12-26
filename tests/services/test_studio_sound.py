"""The sound pass: ElevenLabs effects under each shot, a score, and how both are mixed."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

sound = importlib.import_module("orchestrator.studio.sound")
edit = importlib.import_module("orchestrator.studio.edit")
brief_mod = importlib.import_module("orchestrator.studio.brief")
mp = importlib.import_module("orchestrator.studio.media_providers")
platform_specs = importlib.import_module("orchestrator.studio.platform_specs")
eleven = importlib.import_module("orchestrator.studio.providers.elevenlabs")
gen = importlib.import_module("orchestrator.studio_generation")
studio_sound = importlib.import_module("orchestrator.studio_sound")
render = importlib.import_module("orchestrator.studio_render")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
spend = importlib.import_module("orchestrator.storage_spend")
timeline = importlib.import_module("render_worker.timeline")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401
from test_studio_shoot import (  # noqa: F401
    BRIEF,
    _locked,
    _Provider,
    _registry,
    legal_clear,
    storage,
)


def _brief(**overrides):
    return brief_mod.normalize_brief(
        {"title": "Paper Boat", **BRIEF, "tone": "hopeful", **overrides}
    )[0]


# ---------------------------------------------------------------------------
# Rules (pure)
# ---------------------------------------------------------------------------


def test_effect_jobs_and_prompts() -> None:
    plan = [
        {
            "shots": [
                {
                    "id": "s0",
                    "description": "Pip sails",
                    "location": "flooded street",
                    "duration_s": 6,
                    "dialogue": "Home.",
                },
                {"id": "s1", "description": "storm", "duration_s": 45},
                {"id": "s2", "description": "gone", "duration_s": 4, "status": "rejected"},
                {"id": "s3", "description": "blink", "duration_s": 0.2},
                {"id": "s4", "description": "done", "duration_s": 3},
            ]
        }
    ]
    jobs = sound.effect_jobs(plan, _brief(), have={"s4"})
    assert [(j.shot_id, j.duration_s, j.gain_db) for j in jobs] == [
        ("s0", 6.0, sound.SFX_UNDER_DIALOGUE_GAIN_DB),
        ("s1", 30.0, sound.SFX_GAIN_DB),
    ]
    assert "Setting: flooded street." in jobs[0].prompt and "Mood: hopeful." in jobs[0].prompt
    assert "No music, no speech" in jobs[1].prompt and "Setting" not in jobs[1].prompt
    assert "No vocals, no lyrics" in sound.score_prompt(_brief())
    assert "Mood: warm" in sound.score_prompt(_brief(tone=""))
    assert sound.score_seconds(5) == 15 and sound.score_seconds(1800) == 180


def test_render_spec_mixes_effects_under_the_picture() -> None:
    cut = edit.Cut(
        items=[
            edit.CutItem("s0", "a0", "s3://b/a0.mp4", 4.0),
            edit.CutItem("s1", "a1", "s3://b/a1.mp4", 3.0),
        ]
    )
    platform = platform_specs.get_platform_spec("youtube")
    spec = edit.render_spec(
        cut,
        platform,
        cues=[],
        voice=[
            {"asset_id": "v", "uri": "s3://b/v.wav", "shot_id": "s0", "kind": "voice"},
            {
                "asset_id": "x",
                "uri": "s3://b/x.mp3",
                "shot_id": "s1",
                "kind": "sfx",
                "metadata": {"gain_db": -16},
            },
            {
                "asset_id": "y",
                "uri": "s3://b/y.mp3",
                "shot_id": "s0",
                "kind": "sfx",
                "metadata": {"gain_db": "loud"},
            },
        ],
    )
    assert spec["voice"] == [
        {"name": "v.wav", "start_s": 0.0},
        {"name": "x.mp3", "start_s": 4.0, "gain_db": -16.0},
        {"name": "y.mp3", "start_s": 0.0, "gain_db": -8.0},
    ]
    music, cues = render._audio_beds(
        [
            {"asset_id": "m", "kind": "music", "uri": "s3://b/m.wav", "created_at": "1"},
            {
                "asset_id": "x1",
                "kind": "sfx",
                "uri": "s3://b/x1.mp3",
                "shot_id": "s1",
                "created_at": "1",
            },
            {
                "asset_id": "x2",
                "kind": "sfx",
                "uri": "s3://b/x2.mp3",
                "shot_id": "s1",
                "created_at": "2",
            },
            {
                "asset_id": "v1",
                "kind": "voice",
                "uri": "s3://b/v1.wav",
                "shot_id": "s1",
                "created_at": "1",
            },
            {
                "asset_id": "d",
                "kind": "sfx",
                "uri": "dryrun://x",
                "shot_id": "s0",
                "created_at": "3",
            },
        ],
        cut,
    )
    assert music["asset_id"] == "m" and {c["asset_id"] for c in cues} == {"x2", "v1"}


def test_worker_repeats_a_short_score() -> None:
    probes = {
        n: {"has_video": n.endswith(".mp4"), "has_audio": True, "duration_s": 3.0}
        for n in ("a.mp4", "m.wav", "x.mp3")
    }
    spec = timeline.parse_spec(
        {
            "width": 640,
            "height": 360,
            "fps": 24,
            "clips": [{"name": "a.mp4", "duration_s": 3}],
            "voice": [{"name": "x.mp3", "start_s": 0, "gain_db": -8}],
            "music": {"name": "m.wav"},
        },
        probes,
    )
    argv = timeline.build_command(
        spec,
        inputs_dir="/in",
        output_path="/o.mp4",
        captions_path=None,
        ffmpeg="ffmpeg",
        max_output_bytes=10,
        threads=1,
    )
    music_at = argv.index("/in/m.wav")
    assert argv[music_at - 5 : music_at] == [
        "-stream_loop",
        "-1",
        "-protocol_whitelist",
        "file",
        "-i",
    ]
    assert "-stream_loop" not in argv[: argv.index("/in/x.mp3")]
    graph = argv[argv.index("-filter_complex") + 1]
    assert "volume=-8dB[voice0]" in graph


# ---------------------------------------------------------------------------
# The ElevenLabs adapter
# ---------------------------------------------------------------------------


def _eleven(handler, **kwargs):
    return eleven.ElevenLabsSfxProvider(
        api_key="sk-test",
        sfx_per_second=0.01,
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        **kwargs,
    )


def test_elevenlabs_generates_an_effect(monkeypatch) -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"ID3audio", headers={"character-cost": "240"})

    provider = _eleven(handler)
    request = mp.MediaRequest(
        kind=mp.MediaKind.SFX,
        prompt="rain on paper",
        duration_s=45,
        options={"prompt_influence": 3, "loop": True},
    )
    result = asyncio.run(provider.generate(request))
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/sound-generation"
    assert seen[0].url.params["output_format"] == "mp3_44100_128"
    assert seen[0].headers["xi-api-key"] == "sk-test"
    assert body == {
        "text": "rain on paper",
        "duration_seconds": 30.0,
        "prompt_influence": 1.0,
        "loop": True,
        "model_id": "eleven_text_to_sound_v3",
    }
    assert result.content == b"ID3audio" and result.mime_type == "audio/mpeg"
    assert result.cost_usd == pytest.approx(0.3) and result.metadata["billed_characters"] == "240"
    assert provider.estimate_cost(mp.MediaRequest(kind=mp.MediaKind.SFX, prompt="x")) == 0.05
    odd = mp.MediaRequest(
        kind=mp.MediaKind.SFX, prompt="x", duration_s=0.1, options={"prompt_influence": "bad"}
    )
    asyncio.run(provider.generate(odd))
    assert json.loads(seen[-1].content)["duration_seconds"] == 0.5
    assert json.loads(seen[-1].content)["prompt_influence"] == eleven.DEFAULT_PROMPT_INFLUENCE
    for fmt, mime in (
        ("wav_44100", "audio/wav"),
        ("opus_48000_64", "audio/ogg"),
        ("pcm_16000", "application/octet-stream"),
    ):
        monkeypatch.setenv("STUDIO_ELEVENLABS_SFX_FORMAT", fmt)
        assert asyncio.run(provider.generate(odd)).mime_type == mime
    monkeypatch.setenv("STUDIO_ELEVENLABS_BASE_URL", "https://eu.example/v1/")
    asyncio.run(provider.generate(odd))
    assert str(seen[-1].url).startswith("https://eu.example/v1/sound-generation")


def test_elevenlabs_errors() -> None:
    def answer(status, text):
        return _eleven(lambda request: httpx.Response(status, text=text))

    sfx = mp.MediaRequest(kind=mp.MediaKind.SFX, prompt="x", duration_s=2)
    with pytest.raises(mp.ProviderRefusal):
        asyncio.run(answer(422, "blocked by our safety policy").generate(sfx))
    with pytest.raises(mp.ProviderError, match="401"):
        asyncio.run(answer(401, "bad key").generate(sfx))
    with pytest.raises(mp.ProviderError, match="no audio"):
        asyncio.run(answer(200, "").generate(sfx))

    def down(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(mp.ProviderError, match="request failed"):
        asyncio.run(_eleven(down).generate(sfx))
    with pytest.raises(ValueError):
        asyncio.run(answer(200, "x").generate(mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="x")))
    with pytest.raises(ValueError):
        eleven.ElevenLabsSfxProvider(api_key="", sfx_per_second=0.01)


def test_registry_adds_effects_with_a_key(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "gemini")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    plain = gen.registry_for({"gemini_api_key": "g"})
    assert mp.MediaKind.SFX not in plain.configured_kinds()
    full = gen.registry_for({"gemini_api_key": "g", "elevenlabs_api_key": "e"})
    assert full.provider_for(mp.MediaKind.SFX).name == "elevenlabs"
    monkeypatch.setenv("ELEVENLABS_API_KEY", "env-key")
    snap = gen.providers_snapshot()
    assert snap["sfx_provider"]["key_in_environment"] is True
    assert snap["sfx_provider"]["terms"]["terms_url"].endswith("sound-effects-terms")
    assert "sfx_per_second" in snap["rates"]


# ---------------------------------------------------------------------------
# The sound pass against PostgreSQL
# ---------------------------------------------------------------------------


def test_sound_pass_makes_effects_and_a_score(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(db)
    provider = _Provider(cost=0.25)
    report = asyncio.run(studio_sound.run_sound(None, pid, {}, registry=_registry(provider)))
    assert report["effects_made"] == 4 and report["score"] == "made", report
    assert report["spent_usd"] == pytest.approx(1.25) and report["problems"] == []
    effects = storage_assets.list_assets(None, pid, kind="sfx")
    assert {a["shot_id"] for a in effects} == {"s0", "s1", "s2", "s3"}
    assert next(a for a in effects if a["shot_id"] == "s0")["metadata"]["gain_db"] == -16
    score = storage_assets.list_assets(None, pid, kind="music")[0]
    assert score["role"] == "music" and score["metadata"]["cue"] == "score"
    prompts = [r for r in provider.requests if r.kind is mp.MediaKind.MUSIC]
    assert prompts[0].duration_s == 90
    again = asyncio.run(studio_sound.run_sound(None, pid, {}, registry=_registry(_Provider())))
    assert again["effects_existing"] == 4 and again["effects_made"] == 0
    assert again["score"] == "existing"
    assert sp.get_production(None, pid)["metadata"]["sound"]["score"] == "existing"
    with pytest.raises(LookupError):
        asyncio.run(studio_sound.run_sound(None, "missing", {}, registry=_registry(provider)))


def test_sound_pass_never_stops_the_production(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)

    class _VideoOnly(_Provider):
        kinds = frozenset({mp.MediaKind.VIDEO, mp.MediaKind.IMAGE})

    pid = _locked(db)
    bare = asyncio.run(studio_sound.run_sound(None, pid, {}, registry=_registry(_VideoOnly())))
    assert bare["effects_made"] == 0 and bare["score"] == "missing"
    assert (
        any("ElevenLabs" in s for s in bare["skipped"])
        and "score: no music provider" in bare["skipped"]
    )

    troubled = _Provider(always_fail=["moment: Pip shot 1"], refuse=["Original instrumental"])
    report = asyncio.run(studio_sound.run_sound(None, pid, {}, registry=_registry(troubled)))
    reasons = sorted(p["reason"] for p in report["problems"])
    assert report["effects_made"] == 3 and reasons == ["failed", "refused"], report
    assert report["score"] == "missing"

    capped = _locked(db, cap=0.6)
    tight = asyncio.run(
        studio_sound.run_sound(None, capped, {}, registry=_registry(_Provider(cost=0.5)))
    )
    assert any(p["reason"] == "cap" for p in tight["problems"])
