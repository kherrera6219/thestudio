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
spotting = importlib.import_module("orchestrator.studio.spotting")
llm = importlib.import_module("orchestrator.llm_delegation")
render_client = importlib.import_module("orchestrator.render_client")
storage_shots = importlib.import_module("orchestrator.storage_shots")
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


def _shot(**fields):
    return {"id": "s0", "description": "Pip catches the ball", "duration_s": 4, **fields}


def _jobs(shot, spotted, **kwargs):
    seconds = kwargs.pop("seconds", 4.0)
    return sound.effect_jobs(shot, _brief(), spotted, seconds=seconds, marks={}, **kwargs)


def test_a_shot_nobody_watched_gets_one_effect_from_its_text() -> None:
    plan = [
        {
            "shots": [
                _shot(),
                _shot(id="s1", status="rejected"),
                _shot(id="s2", duration_s=0.2),
                _shot(id="s3", metadata={"left_out": True}),
            ]
        }
    ]
    assert [s["id"] for s in sound.shots_with_sound(plan)] == ["s0"]
    unseen = spotting.Spotting("")
    spoken = _shot(location="flooded street", dialogue="Home.")
    (job,) = _jobs(spoken, unseen, seconds=45)
    assert (job.duration_s, job.gain_db) == (30.0, sound.SFX_UNDER_DIALOGUE_GAIN_DB)
    assert "Setting: flooded street." in job.prompt and "Mood: hopeful." in job.prompt
    (noted,) = _jobs(_shot(metadata={"sound_notes": "a deep thump"}), unseen)
    assert "To be heard: a deep thump." in noted.prompt and "No music, no speech" in noted.prompt
    assert noted.gain_db == sound.SFX_GAIN_DB and "Setting" not in noted.prompt
    assert _jobs(_shot(), unseen, have=[("effects", 0.0)]) == []


def test_the_score_follows_the_brief_and_the_storyboard() -> None:
    assert "No vocals, no lyrics" in sound.score_prompt(_brief())
    assert "Mood: warm" in sound.score_prompt(_brief(tone=""))
    assert sound.score_seconds(5) == 15 and sound.score_seconds(1800) == 180
    shots = [
        _shot(metadata={"music_notes": note, "left_out": out})
        for note, out in (("quiet", False), ("quiet", False), ("no", True), ("drums", False))
    ]
    notes = sound.music_notes([{"shots": shots}])
    assert notes == "quiet; drums"
    assert "In the order of the film: quiet; drums." in sound.score_prompt(_brief(), "", notes)


CATCH = {
    "background": " a windy  field ",
    "moments": [
        {"at_s": 2.4, "sound": "leather thump", "seconds": 0.1, "level": "LOUD"},
        {"at_s": 0.5, "sound": "footsteps", "seconds": 20, "level": "huge"},
        {"at_s": 9, "sound": "after the end"},
        {"at_s": "soon", "sound": "no time"},
        {"at_s": 1, "sound": ""},
        "noise",
    ],
}


def test_the_answer_of_the_sound_effects_role() -> None:
    spotted = spotting.parse(CATCH, start_s=0, end_s=4)
    assert spotted.background == "a windy field" and spotted.watched
    assert [(m.at_s, m.sound, m.seconds, m.level) for m in spotted.moments] == [
        (0.5, "footsteps", 6.0, "normal"),
        (2.4, "leather thump", 0.5, "loud"),
    ]
    # With room for one, the one named first stays.
    assert spotting.parse(CATCH, start_s=0, end_s=4, most=1).moments[0].sound == "leather thump"
    assert spotting.from_dict(json.loads(json.dumps(spotted.to_dict()))) == spotted
    for unusable in (None, "text", {"background": "wind"}, []):
        assert spotting.parse(unusable, start_s=0, end_s=4) is None
    # Nothing to add is an answer too.
    assert _jobs(_shot(), spotting.parse({"moments": []}, start_s=0, end_s=4)) == []

    jobs = _jobs(_shot(), spotted)
    assert [(j.key, j.gain_db, j.duration_s) for j in jobs] == [
        (("effects", 0.0), -8.0, 4.0),
        (("moment", 0.5), -8.0, 6.0),
        (("moment", 2.4), -4.0, 0.5),
    ]
    assert "a windy field" in jobs[0].prompt and jobs[2].prompt.startswith("leather thump.")
    quieter = _jobs(_shot(dialogue="Mine!"), spotted, have=[("moment", 0.5)])
    assert [j.gain_db for j in quieter] == [-16.0, -12.0]


def test_what_the_sound_effects_role_is_shown() -> None:
    assert spotting.frame_times(1, 3) == [1, 1.25, 1.5, 1.75, 2, 2.25, 2.5, 2.75]
    assert len(spotting.frame_times(0, 15)) == 16 and spotting.frame_times(2, 2) == [2]
    assert [spotting.moments_each(n) for n in (0, 6, 100, 300)] == [4, 4, 2, 0]
    shot = _shot(location="field", narration="He has it.", metadata={"sound_notes": "a gulp"})
    frames = [{"at_s": 0.25, "b64": "AAAA"}]
    ask = {"start_s": 0, "end_s": 4, "frames": frames}
    prompt = spotting.build_prompt(_brief(), shot, **ask, audio_b64="BBBB")
    assert "Frame at 0.25s: [data:image/jpeg;base64,AAAA]" in prompt
    assert "[data:audio/mpeg;base64,BBBB]" in prompt and "out what it already does" in prompt
    assert "they go before your own choice: a gulp." in prompt and "He has it." in prompt
    seen = spotting.build_prompt(_brief(), shot, start_s=0, end_s=4, frames=[], video="VIDEO")
    assert "VIDEO" in seen and "out what it already does" in seen and "can't hear" not in seen
    assert "can't hear" in spotting.build_prompt(_brief(), shot, **ask)


def test_a_saved_spotting_holds_while_the_same_clip_is_shown() -> None:
    saved = {"id": "x", "asset_id": "a1", "from_s": 0.0, "to_s": 4.0}
    assert spotting.still_fits(saved, ["a1"], 1.0, 4.1)
    assert not spotting.still_fits(saved, ["a1"], 0.0, 5.0)
    assert not spotting.still_fits(saved, ["a2"], 0.0, 4.0)
    assert not spotting.still_fits(None, ["a1"], 0.0, 4.0)
    assert not spotting.still_fits({"asset_id": "a1"}, ["a1"], 0.0, 4.0)
    repaired = {"asset_id": "a2", "metadata": {"repair_of": "a1"}}
    first = {"asset_id": "a1", "metadata": {"repair_of": "a2"}}  # a circle must end
    assert spotting.versions(repaired, {"a1": first, "a2": repaired}) == ["a2", "a1"]


def _effect(name: str, cue: str, spot: str, at: float = 0.0, clip: str = "a0", made: str = "1"):
    return {
        "asset_id": name,
        "uri": f"s3://b/{name}.mp3",
        "shot_id": "s0",
        "kind": "sfx",
        "created_at": made,
        "metadata": {"cue": cue, "spotting": spot, "at_s": at, "clip_asset_id": clip},
    }


def test_timed_sounds_follow_their_picture() -> None:
    made = [
        _effect("old", "effects", ""),
        _effect("bed", "effects", "p", made="2"),
        _effect("step", "moment", "p", 0.5, made="2"),
        _effect("catch", "moment", "p", 2.4, made="2"),
    ]

    def heard(item):
        cut = edit.Cut(items=[edit.CutItem("x", "z", "s3://b/z.mp4", 2.0), item])
        _music, cues = render._audio_beds(made, cut)
        spec = edit.render_spec(
            cut, platform_specs.get_platform_spec("youtube"), cues=[], voice=made
        )
        # What the film is made of and what is mixed are the same, but for replaced effects.
        assert {c["name"] for c in spec["voice"]} - {"old.mp3"} == {
            f"{c['asset_id']}.mp3" for c in cues
        } or item.asset_id != "a0"
        return cues, {c["name"]: c for c in spec["voice"]}

    cues, spec = heard(edit.CutItem("s0", "a0", "s3://b/a0.mp4", 4.0))
    assert [c["asset_id"] for c in cues] == ["bed", "step", "catch"]
    assert spec["bed.mp3"] == {
        "name": "bed.mp3",
        "start_s": 2.0,
        "gain_db": -8.0,
        "length_s": 4.0,
    }
    assert spec["catch.mp3"]["start_s"] == 4.4 and spec["catch.mp3"]["skip_silence"] is True
    # Trimmed by a second at the front: the catch moves with its picture, the step is gone.
    cues, spec = heard(edit.CutItem("s0", "a0", "s3://b/a0.mp4", 3.0, in_s=1.0))
    assert [c["asset_id"] for c in cues] == ["bed", "catch"]
    assert spec["catch.mp3"]["start_s"] == 3.4 and "step.mp3" not in spec
    # Another take moves differently, so only the background stays.
    cues, _spec = heard(edit.CutItem("s0", "a9", "s3://b/a9.mp4", 4.0))
    assert [c["asset_id"] for c in cues] == ["bed"]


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


class _Watched:
    """A render worker that shows a clip, and a role that hears a catch in it."""

    def __init__(self, answer=CATCH):
        self.answer = answer
        self.asked: list[dict] = []
        self.prompts: list[str] = []

    async def keyframes(self, payload):
        self.asked.append(payload)
        return {"frames": [{"at_s": 0.0, "b64": "AAAA"}], "audio_b64": "BBBB"}

    async def model(self, **kwargs):
        if kwargs["agent_id"] == studio_sound.SOUND_AGENT_ID:
            self.prompts.append(kwargs["prompt"])
            return self.answer, "gemini", "g", "r"
        return {"flags": []}, "gemini", "g", "r"


def _clip(pid: str, storage, sid: str = "s1", **metadata) -> str:
    storage[f"productions/{pid}/{sid}.mp4"] = b"clip"
    asset = storage_assets.record_asset(
        None,
        pid,
        kind="video",
        role="clip",
        uri=f"s3://studio/productions/{pid}/{sid}.mp4",
        shot_plan_id=sid,
        duration_s=6.0,
        metadata=metadata,
    )
    return asset["asset_id"]


def _sound(pid: str, watched, provider=None):
    provider = provider or _Provider(cost=0.01)
    return asyncio.run(
        studio_sound.run_sound(None, pid, {}, registry=_registry(provider), client=watched)
    )


def _effects(pid: str, sid: str) -> list[dict]:
    return [a for a in storage_assets.list_assets(None, pid, kind="sfx") if a["shot_id"] == sid]


def test_the_clip_is_watched_once_and_every_sound_made_once(db, storage, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    watched = _Watched()
    monkeypatch.setattr(llm, "_call_with_agent_system", watched.model)
    pid = _locked(db)
    clip = _clip(pid, storage)
    report = _sound(pid, watched, _Provider(always_fail=["leather thump"], cost=0.01))
    # Three shots without a clip get one effect each; the filmed one a background and a step.
    assert report["effects_made"] == 5 and report["effects_timed"] == 1, report
    assert report["shots_watched"] == 1 and [p["reason"] for p in report["problems"]] == ["failed"]
    assert len(watched.asked[0]["at_s"]) == 16 and "video" in watched.asked[0]
    kept = next(s for s in storage_shots.get_shot_plan(None, pid)[0]["shots"] if s["id"] == "s1")[
        "metadata"
    ]["sound_spotting"]
    assert kept["asset_id"] == clip and [m["at_s"] for m in kept["moments"]] == [0.5, 2.4]

    # Carrying on makes only the sound that is missing, without watching again.
    again = _sound(pid, watched)
    assert (again["effects_made"], again["effects_timed"], again["shots_watched"]) == (1, 1, 0)
    assert again["effects_existing"] == 3 and len(watched.prompts) == 1
    assert _sound(pid, watched)["effects_existing"] == 4
    assert len(_effects(pid, "s1")) == 3

    # A repaired clip moves the same way; a new take is watched anew.
    _clip(pid, storage, repair_of=clip)
    assert _sound(pid, watched)["shots_watched"] == 0
    _clip(pid, storage)
    assert _sound(pid, watched)["shots_watched"] == 1 and len(_effects(pid, "s1")) == 6


@pytest.mark.parametrize("trouble", ["worker", "answer", "file", "money"])
def test_a_clip_that_cannot_be_watched_gets_a_plain_effect(
    db, storage, monkeypatch, trouble
) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    watched = _Watched(None if trouble == "answer" else CATCH)
    monkeypatch.setattr(llm, "_call_with_agent_system", watched.model)
    pid = _locked(db)
    _clip(pid, storage)
    if trouble == "file":
        storage.clear()
    if trouble == "worker":

        async def down(_payload):
            raise render_client.RenderFailed("no picture")

        watched.keyframes = down
    if trouble == "money":

        async def refused(*_args, **_kwargs):
            raise spend.SpendRefused("nothing left", scope="production")

        monkeypatch.setattr(studio_sound, "_watch", refused)
    report = _sound(pid, watched)
    assert report["effects_made"] == 4 and report["effects_timed"] == 0, report
    assert report["shots_watched"] == 0 and report["problems"] == []
    (effect,) = _effects(pid, "s1")
    assert effect["metadata"]["cue"] == "effects"


def test_gemini_watches_the_video_itself(db, storage, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    watched = _Watched()
    monkeypatch.setattr(llm, "_call_with_agent_system", watched.model)
    pid = _locked(db)
    _clip(pid, storage)
    pictures = watched.keyframes

    async def with_video(payload):
        extra = {"video_b64": "CCCC", "measurements": {"duration_s": 6.0}}
        return {**await pictures(payload), **(extra if payload["video"] else {})}

    watched.keyframes = with_video
    monkeypatch.setattr(studio_sound.studio_intake, "takes_video", lambda _agent: True)
    assert _sound(pid, watched)["effects_timed"] == 2
    (prompt,) = watched.prompts
    assert "[data:video/mp4;fps=8;seconds=6.0;base64,CCCC]" in prompt
    # Its own pictures and sound are in it, so nothing is sent twice.
    assert "Frame at" not in prompt and "data:audio" not in prompt

    # Another model gets the pictures, and is told that it can't hear.
    monkeypatch.setattr(studio_sound.studio_intake, "takes_video", lambda _agent: False)
    _clip(pid, storage)
    _sound(pid, watched)
    assert "Frame at" in watched.prompts[1] and "data:video" not in watched.prompts[1]
    assert watched.asked[-1]["audio"] is False
