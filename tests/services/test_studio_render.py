"""theStudio build-out PR 7: the render worker, the edit, masters and screening."""

from __future__ import annotations

import asyncio
import base64
import importlib
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

timeline = importlib.import_module("render_worker.timeline")
clip_sound = importlib.import_module("render_worker.clip_sound")
sidecars = importlib.import_module("render_worker.sidecars")
measure = importlib.import_module("render_worker.measure")
worker = importlib.import_module("render_worker.main")
tools = importlib.import_module("render_worker.tools")
edit = importlib.import_module("orchestrator.studio.edit")
platform_specs = importlib.import_module("orchestrator.studio.platform_specs")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
render = importlib.import_module("orchestrator.studio_render")
studio_screening = importlib.import_module("orchestrator.studio_screening")
studio_media = importlib.import_module("orchestrator.studio_media")
render_client = importlib.import_module("orchestrator.render_client")
object_store = importlib.import_module("orchestrator.object_store")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg is not installed")


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def media(tmp_path_factory) -> dict[str, bytes]:
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is not installed")
    out = tmp_path_factory.mktemp("media")
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=24",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440",
        "-t",
        "3",
        "-shortest",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(out / "talk.mp4"),
    )
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=360x640:rate=30",
        "-t",
        "2",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(out / "silent.mp4"),
    )
    _ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=320x320", "-frames:v", "1", str(out / "frame.png"))
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=880", "-t", "1", str(out / "line.wav"))
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220", "-t", "12", str(out / "score.wav"))
    return {p.name: p.read_bytes() for p in out.iterdir()}


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# ---------------------------------------------------------------------------
# Timeline and measurement (pure)
# ---------------------------------------------------------------------------


def _raw(**overrides):
    return {
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "clips": [
            {"name": "a.mp4", "duration_s": 2},
            {"name": "b.png", "duration_s": 1, "still": True},
        ],
        **overrides,
    }


def test_parse_spec_validates() -> None:
    spec = timeline.parse_spec(
        _raw(
            voice=[{"name": "v.wav", "start_s": 1}],
            music={"name": "m.wav"},
            captions=[
                {"start_s": 0, "end_s": 1, "text": "Hi"},
                {"start_s": 1, "end_s": 2, "text": " "},
            ],
        ),
        {"a.mp4": {"has_audio": True}},
    )
    assert spec.duration_s == 3 and spec.clips[0].has_audio and spec.clips[1].still
    assert spec.music.gain_db == -16 and len(spec.captions) == 1
    bad = [
        ("not a dict", "object"),
        (_raw(width=1081), "even"),
        (_raw(width="wide"), "number"),
        (_raw(fps=float("nan")), "between"),
        (_raw(clips=[]), "at least one"),
        (_raw(clips=["x"]), "object"),
        (_raw(clips=[{"name": "../etc", "duration_s": 2}]), "unsafe"),
        (_raw(clips=[{"name": "a..b", "duration_s": 2}]), "unsafe"),
        (_raw(clips=[{"name": "a", "duration_s": 0.01}]), "between"),
        (_raw(clips=[{"name": "a", "duration_s": 400}] * 401), "too many"),
        (_raw(max_duration_s=2), "limit"),
    ]
    for raw, message in bad:
        with pytest.raises(timeline.SpecError, match=message):
            timeline.parse_spec(raw)


def test_build_command_graph() -> None:
    spec = timeline.parse_spec(
        _raw(
            voice=[{"name": "v.wav", "start_s": 1.5}],
            music={"name": "m.wav", "gain_db": -20},
            captions=[{"start_s": 0, "end_s": 1, "text": "Hi"}],
            burn_captions=True,
        ),
        {"a.mp4": {"has_audio": True}},
    )
    argv = timeline.build_command(
        spec,
        inputs_dir="/w/in",
        output_path="/w/out.mp4",
        captions_path="C:/w/cap's.srt",
        threads=0,
    )
    graph = argv[argv.index("-filter_complex") + 1]
    assert argv.count("-protocol_whitelist") == 4 and "-loop" in argv
    assert "[0:a]atrim" in graph and "anullsrc" in graph and "concat=n=2" in graph
    assert "subtitles='C\\:/w/cap\\'s.srt'" in graph and "[vsub]" in graph
    assert "adelay=1500|1500" in graph and "volume=-20dB" in graph and "amix=inputs=3" in graph
    assert "loudnorm=I=-14" in graph and argv[-1] == "/w/out.mp4"
    assert (
        argv[argv.index("-threads") + 1] == "1"
        and argv[max(i for i, a in enumerate(argv) if a == "-t") + 1] == "3.000"
    )
    plain = timeline.build_command(
        timeline.parse_spec(_raw(), {"a.mp4": {"has_audio": True}}), inputs_dir="i", output_path="o"
    )
    plain_graph = plain[plain.index("-filter_complex") + 1]
    assert "[acat]loudnorm" in plain_graph and "subtitles" not in plain_graph
    silent = timeline.build_command(timeline.parse_spec(_raw()), inputs_dir="i", output_path="o")
    assert (
        "[acat]anull[aout]" in silent[silent.index("-filter_complex") + 1]
    )  # no NaN from loudnorm
    landscape = timeline.parse_spec(
        _raw(
            width=1920,
            height=1080,
            burn_captions=True,
            captions=[{"start_s": 0, "end_s": 1, "text": "x"}],
        )
    )
    wide = timeline.build_command(landscape, inputs_dir="i", output_path="o", captions_path="c.srt")
    assert "FontSize=18" in wide[wide.index("-filter_complex") + 1]


def test_clips_are_brought_to_one_level_with_a_fade_at_each_cut() -> None:
    clips = [{"name": f"{n}.mp4", "duration_s": 2} for n in range(5)]
    spec = timeline.parse_spec(
        {"width": 640, "height": 360, "clips": clips},
        {f"{n}.mp4": {"has_audio": True} for n in range(5)},
    )
    even = clip_sound.level_clips(spec, {0: -20.0, 1: -38.5, 2: -23.0, 3: -60.0})
    # The middle one sets the level, a far one moves by 12 dB, silence and the unmeasured stay.
    assert [c.gain_db for c in even.clips] == [-3.0, 12.0, 0.0, 0.0, 0.0]
    assert clip_sound.level_clips(spec, {0: -20.0, 3: -60.0}) == spec
    graph = " ".join(timeline.loudness_pass_command(even, inputs_dir="i"))
    assert graph.count("afade=t=in:d=0.03,afade=t=out:st=1.970:d=0.03") == 5
    assert "volume=-3dB" in graph and "volume=12dB" in graph and graph.count("volume=") == 2


def test_the_sound_of_a_clip_runs_on_under_the_next_one() -> None:
    clips = [
        {"name": "a.mp4", "duration_s": 2, "in_s": 0.5},
        {"name": "b.mp4", "duration_s": 2},
        {"name": "c.mp4", "duration_s": 2, "enter": "fade"},
    ]
    seen = {name: {"has_audio": True, "duration_s": 4} for name in ("a.mp4", "b.mp4", "c.mp4")}
    spec = timeline.parse_spec({"width": 640, "height": 360, "clips": clips}, seen)
    # The second one runs on into a cross-fade already, and nothing follows the third.
    assert clip_sound.sound_tails(spec.clips) == {0: 0.3}
    graph = " ".join(timeline.loudness_pass_command(spec, inputs_dir="i"))
    assert "atrim=start=2.500:duration=0.300" in graph and "adelay=2000:all=1[t0]" in graph
    assert "[ajoined][t0]amix=inputs=2:duration=first:normalize=0[acat]" in graph
    seen["a.mp4"]["duration_s"] = 2.5  # every second of it is shown
    spec = timeline.parse_spec({"width": 640, "height": 360, "clips": clips}, seen)
    assert clip_sound.sound_tails(spec.clips) == {}
    part = measure.loudness_command("x", in_s=1, duration_s=2.5)
    assert part[part.index("-ss") : part.index("-i")] == ["-ss", "1.000", "-t", "2.500"]


def test_loudness_is_measured_before_the_render() -> None:
    spec = timeline.parse_spec(
        _raw(voice=[{"name": "v.wav", "start_s": 1}]), {"a.mp4": {"has_audio": True}}
    )
    argv = timeline.loudness_pass_command(spec, inputs_dir="i")
    graph = argv[argv.index("-filter_complex") + 1]
    # Only the inputs that have sound, and no picture.
    assert argv.count("-i") == 2 and ":v]" not in graph and "concat=n=2:v=0:a=1[acat]" in graph
    assert "[1:a]" in graph and "print_format=json" in graph
    found = measure.parse_loudnorm(
        '[Parsed] {"input_i":"-30.1","input_tp":"-9.5","input_lra":"14.2",'
        '"input_thresh":"-40.3","target_offset":"0.2"}'
    )
    assert found is not None
    final = timeline.build_command(
        spec, inputs_dir="i", output_path="o", loudness=timeline.Loudness(**found)
    )
    text = final[final.index("-filter_complex") + 1]
    assert "LRA=14.2:measured_I=-30.1" in text and "linear=true" in text
    assert final[final.index("-b:a") + 1] == "320k"
    for bad in ("", "{}", '{"input_i":"-inf"}', "} {"):
        assert measure.parse_loudnorm(bad) is None
    assert (
        measure.parse_loudnorm(
            '{"input_i":"-inf","input_tp":"0","input_lra":"0","input_thresh":"0",'
            '"target_offset":"0"}'
        )
        is None
    )


def test_srt_and_measure_parsers() -> None:
    text = sidecars.srt(
        [timeline.Caption(0, 1.5, "Hello"), timeline.Caption(3661.25, 3661.25, "Hour")]
    )
    assert "00:00:00,000 --> 00:00:01,500\nHello" in text
    assert "01:01:01,250 --> 01:01:01,350" in text
    probe = measure.parse_probe(
        '{"streams":[{"codec_type":"video","width":1080,"height":1920,"avg_frame_rate":"30000/1001",'
        '"codec_name":"h264"},{"codec_type":"audio","codec_name":"aac"}],'
        '"format":{"duration":"6.0","format_name":"mp4"}}'
    )
    assert probe["fps"] == pytest.approx(29.97) and probe["has_audio"] and probe["duration_s"] == 6
    empty = measure.parse_probe("not json")
    assert empty["has_video"] is False and empty["duration_s"] is None
    odd = measure.parse_probe(
        '{"streams":[{"codec_type":"video","r_frame_rate":"0/0",'
        '"duration":"x"}],"format":{"duration":"n/a"}}'
    )
    assert odd["fps"] is None and odd["duration_s"] is None
    assert measure._rate("25") == 25 and measure._rate("x") is None and measure._rate("a/b") is None
    loud = measure.parse_loudness("I: -30.0 LUFS\nSummary:\n  I:  -14.2 LUFS\n  Peak:  -1.9 dBFS")
    assert loud == {"integrated_lufs": -14.2, "true_peak_db": -1.9}
    assert measure.parse_loudness("") == {"integrated_lufs": None, "true_peak_db": None}
    assert "-protocol_whitelist" in measure.probe_command("x") and "ebur128=peak=true" in " ".join(
        measure.loudness_command("x")
    )


# ---------------------------------------------------------------------------
# The render worker service
# ---------------------------------------------------------------------------


def test_worker_health_auth_and_input_errors(monkeypatch) -> None:
    api = TestClient(worker.app)
    assert api.get("/healthz").json() == {"status": "ok"}
    monkeypatch.setattr(tools, "installed", lambda: {"ffmpeg": None, "ffprobe": "/x"})
    assert api.get("/readyz").status_code == 503
    assert api.post("/render", json={"spec": {}}).status_code == 503
    monkeypatch.setattr(tools, "installed", lambda: {"ffmpeg": "/x", "ffprobe": "/x"})
    assert api.get("/readyz").json()["status"] == "ready"
    monkeypatch.setenv("RENDER_WORKER_API_KEY", "k" * 32)
    assert api.post("/render", json={"spec": {}}).status_code == 401
    headers = {"x-api-key": "k" * 32}
    assert (
        api.post(
            "/render", headers=headers, json={"spec": {}, "inputs": {"../x": "AA=="}}
        ).status_code
        == 422
    )
    assert (
        api.post(
            "/render", headers=headers, json={"spec": {}, "inputs": {"a.mp4": "***"}}
        ).status_code
        == 422
    )
    monkeypatch.setenv("RENDER_MAX_INPUT_BYTES", "2")
    assert (
        api.post(
            "/render", headers=headers, json={"spec": {}, "inputs": {"a.mp4": _b64(b"abcdef")}}
        ).status_code
        == 413
    )
    monkeypatch.setenv("RENDER_MAX_INPUT_BYTES", "bad")
    assert tools.limits()["max_input_bytes"] == 1_500_000_000
    missing = api.post(
        "/render",
        headers=headers,
        json={
            "spec": {
                "clips": [{"name": "a.mp4"}],
                "voice": [{"name": "v.wav"}],
                "music": {"name": "m.wav"},
            },
            "inputs": {"a.mp4": _b64(b"x")},
        },
    )
    assert missing.status_code == 422 and "m.wav, v.wav" in missing.json()["detail"]


@needs_ffmpeg
def test_worker_renders_a_master(media) -> None:
    api = TestClient(worker.app)
    inputs = {name: _b64(body) for name, body in media.items()}
    spec = {
        "width": 540,
        "height": 960,
        "fps": 30,
        "clips": [
            {"name": "talk.mp4", "duration_s": 2.5, "in_s": 0.2},
            {"name": "silent.mp4", "duration_s": 2},
            {"name": "frame.png", "duration_s": 1.5, "still": True},
        ],
        "voice": [{"name": "line.wav", "start_s": 1}],
        "music": {"name": "score.wav"},
        "captions": [{"start_s": 0, "end_s": 2, "text": "Home: at last"}],
        "burn_captions": True,
    }
    out = api.post("/render", json={"spec": spec, "inputs": inputs})
    assert out.status_code == 200, out.text
    body = out.json()
    m = body["measurements"]
    assert (m["width"], m["height"], m["fps"]) == (540, 960, 30)
    assert m["duration_s"] == pytest.approx(6, abs=0.1) and m["has_audio"]
    assert m["integrated_lufs"] == pytest.approx(-14, abs=1)
    assert body["captions_burned"] and "Home: at last" in body["captions_srt"]
    assert base64.b64decode(body["master_b64"])[4:8] == b"ftyp"
    not_media = api.post(
        "/render", json={"spec": spec, "inputs": {**inputs, "talk.mp4": _b64(b"nope")}}
    )
    assert not_media.status_code == 422 and "not a media file" in not_media.json()["detail"]
    audio_clip = api.post(
        "/render",
        json={"spec": {**spec, "clips": [{"name": "line.wav", "duration_s": 1}]}, "inputs": inputs},
    )
    assert audio_clip.status_code == 422 and "no picture" in audio_clip.json()["detail"]
    too_long = api.post("/render", json={"spec": {**spec, "max_duration_s": 2}, "inputs": inputs})
    assert too_long.status_code == 422


def test_worker_reports_ffmpeg_failures(monkeypatch, tmp_path) -> None:
    api = TestClient(worker.app)
    monkeypatch.setattr(tools, "installed", lambda: {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe"})
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        if argv[0] == "ffprobe":
            return subprocess.CompletedProcess(argv, 0, '{"streams":[{"codec_type":"video"}]}', "")
        raise subprocess.TimeoutExpired(argv, 1)

    monkeypatch.setattr(tools, "run_tool", fake_run)
    spec = {"width": 64, "height": 64, "clips": [{"name": "a.mp4", "duration_s": 1}]}
    assert api.post("/render", json={"spec": spec, "inputs": {"a.mp4": "AA=="}}).status_code == 504

    def failing(argv, **kwargs):
        if argv[0] == "ffprobe":
            return subprocess.CompletedProcess(argv, 0, '{"streams":[{"codec_type":"video"}]}', "")
        return subprocess.CompletedProcess(argv, 1, "", "boom")

    monkeypatch.setattr(tools, "run_tool", failing)
    failed = api.post("/render", json={"spec": spec, "inputs": {"a.mp4": "AA=="}})
    assert failed.status_code == 500 and "boom" in failed.json()["detail"]
    bad_spec = api.post("/render", json={"spec": {**spec, "width": 3}, "inputs": {"a.mp4": "AA=="}})
    assert bad_spec.status_code == 422


@needs_ffmpeg
def test_run_tool_applies_limits(tmp_path) -> None:
    done = tools.run_tool(
        ["ffmpeg", "-version"], timeout_s=10, max_file_bytes=1_000_000, cwd=str(tmp_path)
    )
    assert done.returncode == 0 and "ffmpeg version" in done.stdout


# ---------------------------------------------------------------------------
# The edit (pure)
# ---------------------------------------------------------------------------


def _asset(
    aid, shot, kind="video", role="clip", created="2026-12-20T00:00:01", duration=4.0, uri=None
):
    return {
        "asset_id": aid,
        "shot_id": shot,
        "kind": kind,
        "role": role,
        "created_at": created,
        "duration_s": duration,
        "uri": uri or f"s3://studio/p/{aid}.mp4",
    }


PLAN = [
    {
        "shots": [
            {"id": "s0", "duration_s": 3, "dialogue": "Home at last, little boat, " * 4},
            {"id": "s1", "duration_s": 3},
            {"id": "s2", "duration_s": 2.5, "dialogue": "Go."},
            {"id": "s3", "duration_s": 2, "status": "rejected"},
            {"id": "s4", "duration_s": 2},
        ]
    }
]


def test_build_cut_picks_clips_frames_and_gaps() -> None:
    assets = [
        _asset("old", "s0", created="2026-12-20T00:00:00"),
        _asset("new", "s0", duration=2.0),
        _asset("sel", "s1"),
        _asset("later", "s1", created="2026-12-21T00:00:00"),
        _asset("dry", "s2", uri="dryrun://video/x.mp4"),
        _asset("frame", "s2", kind="image", role="storyboard", uri="s3://studio/p/f.png"),
        _asset("ref", None, kind="image", role="character_ref"),
    ]
    cut = edit.build_cut(PLAN, assets, selected_assets={"s1": "sel", "s0": "missing"})
    assert [(i.shot_id, i.asset_id, i.still, i.duration_s) for i in cut.items] == [
        ("s0", "new", False, 2.0),
        ("s1", "sel", False, 3.0),
        ("s2", "frame", True, 2.5),
    ]
    assert cut.gaps == ["s3", "s4"] and cut.duration_s == 7.5
    dry_selected = edit.build_cut(
        PLAN,
        [_asset("dry", "s1", uri="dryrun://v.mp4"), _asset("ok", "s1")],
        selected_assets={"s1": "dry"},
    )
    assert [i.asset_id for i in dry_selected.items] == ["ok"]
    cues = edit.caption_cues(cut)
    assert len(cues) == 3 and cues[-1]["text"] == "Go." and cues[-1]["start_s"] == 5.0
    assert all(c["text"].count("\n") <= 1 for c in cues)
    assert edit.caption_cues(edit.Cut()) == []


def _spoken(*lines: tuple[str, float]) -> edit.Cut:
    return edit.Cut(
        items=[edit.CutItem(f"s{n}", f"a{n}", "u", s, dialogue=t) for n, (t, s) in enumerate(lines)]
    )


def test_captions_stay_long_enough_to_read() -> None:
    line = "The harbour lights are out and nobody has seen the ferry since noon."
    # Too long for its two seconds: it stays up over the silent shot that follows.
    held = edit.caption_cues(_spoken((line, 2), ("", 6)))
    assert len(held) == 1 and held[0]["end_s"] == pytest.approx(len(line) / 17, abs=0.1)
    assert edit.hard_to_read(held) == []
    # Never into the next spoken line, and then the master says so.
    squeezed = edit.caption_cues(_spoken((line, 2), ("Go.", 1)))
    assert squeezed[0]["end_s"] <= 2 and squeezed[1]["start_s"] == 2
    assert edit.hard_to_read(squeezed) == [line]
    # A short word in a long shot comes down again.
    assert edit.caption_cues(_spoken(("Go.", 20)))[0]["end_s"] == 7
    # A long speech breaks after a sentence and gives each part time for its length.
    parts = edit.caption_cues(_spoken((f"Wait. {line} {line}", 12)))
    assert [p["text"].replace("\n", " ") for p in parts] == [f"Wait. {line}", line]
    first, second = (p["end_s"] - p["start_s"] for p in parts)
    assert first > second


def test_masters_spec_and_checks() -> None:
    shapes = edit.masters_for(["tiktok", "youtube_shorts", "youtube", "nope"])
    assert [s.key for s in shapes] == ["tiktok", "youtube"]
    assert [s.key for s in edit.masters_for([])] == ["youtube_shorts"]
    assert [s.key for s in edit.masters_for(["nope"])] == ["youtube_shorts"]
    assert edit.input_name("a/b c", "s3://x/y.MP4") == "abc.mp4"
    assert edit.input_name("", "s3://x/noext") == "asset.bin"
    assert edit.input_name("id", "s3://x/y.weird-ext") == "id.bin"
    cut = edit.build_cut(PLAN, [_asset("a", "s0"), _asset("b", "s2")])
    music = _asset("m", None, kind="music", uri="s3://s/m.wav")
    voice = [_asset("v", "s2", kind="voice", uri="s3://s/v.wav"), _asset("x", "zz", kind="voice")]
    spec = edit.render_spec(
        cut,
        platform_specs.get_platform_spec("tiktok"),
        cues=edit.caption_cues(cut),
        music=music,
        voice=voice,
    )
    assert spec["burn_captions"] and spec["music"]["name"] == "m.wav"
    assert spec["voice"] == [{"name": "v.wav", "start_s": 3.0}]
    capped = platform_specs.get_platform_spec("tiktok", overrides={"max_duration_s": 60})
    assert edit.render_spec(cut, capped, cues=[])["max_duration_s"] == 60
    tiktok = platform_specs.get_platform_spec("tiktok")
    good = {
        "width": 1080,
        "height": 1920,
        "duration_s": 60,
        "fps": 30,
        "integrated_lufs": -14.2,
        "true_peak_db": -1.6,
        "has_audio": True,
    }
    assert edit.technical_check(tiktok, good, captioned=True) == []
    issues = edit.technical_check(
        tiktok, {**good, "has_audio": False, "true_peak_db": -0.2}, captioned=False
    )
    assert len(issues) == 3
    assert edit.review_decision("in_review", "approve") == "delivered"
    assert edit.review_decision("in_review", "changes") == "in_production"
    for status, decision in (("in_production", "approve"), ("in_review", "maybe")):
        with pytest.raises(ValueError):
            edit.review_decision(status, decision)


# ---------------------------------------------------------------------------
# Render end to end against Postgres, fake object storage and the real worker
# ---------------------------------------------------------------------------


@pytest.fixture
def storage(monkeypatch):
    stored: dict[str, bytes] = {}

    def put(settings, key, body, content_type="", metadata=None):
        stored[key] = body
        return {"bucket": "studio", "key": key, "etag": "e", "url": "u"}

    monkeypatch.setattr(object_store, "put_object", put)
    monkeypatch.setattr(object_store, "get_object", lambda settings, key: stored.get(key))
    monkeypatch.setattr(
        object_store,
        "open_object",
        lambda settings, key, byte_range=None: (
            object_store.OpenObject(iter([stored[key]]), len(stored[key]), None)
            if key in stored
            else None
        ),
    )
    return stored


def _worker_client():
    transport = httpx.ASGITransport(app=worker.app)
    return render_client.HttpRenderClient("http://render", transport=transport)


SHOTS = [
    {
        "title": "One",
        "shots": [
            {"id": "s0", "description": "boat", "duration_s": 2.5, "dialogue": "Home."},
            {"id": "s1", "description": "rain", "duration_s": 2},
        ],
    }
]


def _shot_production(storage, media, platforms=("tiktok", "youtube")) -> str:
    pid = sp.create_production(
        None, title="Paper Boat", brief={**GOOD_BRIEF, "platforms": list(platforms)}
    )["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=20)
    storage_shots.replace_shot_plan(None, pid, SHOTS)
    sp.update_production(None, pid, status="in_production")
    for shot, name in (("s0", "talk.mp4"), ("s1", "silent.mp4")):
        key = f"productions/{pid}/video/{shot}.mp4"
        storage[key] = media[name]
        storage_assets.record_asset(
            None,
            pid,
            kind="video",
            uri=f"s3://studio/{key}",
            role="clip",
            shot_plan_id=shot,
            mime_type="video/mp4",
            duration_s=3.0,
            provider="gemini",
            model="veo",
        )
    for kind, name in (("music", "score.wav"), ("voice", "line.wav")):
        key = f"productions/{pid}/{kind}/{name}"
        storage[key] = media[name]
        storage_assets.record_asset(
            None,
            pid,
            kind=kind,
            uri=f"s3://studio/{key}",
            role=kind,
            shot_plan_id="s1" if kind == "voice" else None,
            mime_type="audio/wav",
            provider="gemini",
            model="tts",
        )
    return pid


@needs_ffmpeg
def test_run_render_makes_masters_and_moves_to_review(db, storage, media) -> None:
    pid = _shot_production(storage, media)
    report = asyncio.run(render.run_render(None, pid, client=_worker_client()))
    assert report["status"] == "in_review", report
    assert [m["platform"] for m in report["masters"]] == ["tiktok", "youtube"]
    assert all(m["passed"] for m in report["masters"])
    production = sp.get_production(None, pid)
    assert production["status"] == "in_review"
    masters = storage_assets.list_assets(None, pid, kind="master")
    assert {(m["width"], m["height"]) for m in masters} == {(1080, 1920), (1920, 1080)}
    assert masters[0]["metadata"]["captions_asset_id"]
    assert len(storage_assets.list_assets(None, pid, kind="caption")) == 2
    assert any(k.startswith(f"productions/{pid}/master/") for k in storage)
    # Screening: notes send it back, approval delivers.
    with pytest.raises(sp.pr.ProductionError):
        studio_screening.record_review(None, pid, decision="changes", notes=" ")
    back = studio_screening.record_review(None, pid, decision="changes", notes="Shorter opening")
    assert back["status"] == "in_production"
    again = asyncio.run(render.run_render(None, pid, client=_worker_client()))
    assert again["status"] == "in_review"
    done = studio_screening.record_review(
        None, pid, decision="approve", master_asset_id=masters[0]["asset_id"]
    )
    assert done["status"] == "delivered"
    assert [r["decision"] for r in done["metadata"]["reviews"]] == ["changes", "approve"]
    with pytest.raises(sp.pr.ProductionError):
        studio_screening.record_review(None, pid, decision="approve")
    with pytest.raises(LookupError):
        studio_screening.record_review(None, "missing", decision="approve")


def test_run_render_guards(db, storage, monkeypatch) -> None:
    with pytest.raises(LookupError):
        asyncio.run(render.run_render(None, "missing", client=_worker_client()))
    draft = sp.create_production(None, title="Draft")["production_id"]
    with pytest.raises(sp.pr.ProductionError, match="cannot be rendered"):
        asyncio.run(render.run_render(None, draft, client=_worker_client()))
    pid = sp.create_production(None, title="P", brief=dict(GOOD_BRIEF))["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=20)
    storage_shots.replace_shot_plan(None, pid, SHOTS)
    sp.update_production(None, pid, status="in_production")
    with pytest.raises(sp.pr.ProductionError, match="nothing to render"):
        asyncio.run(render.run_render(None, pid, client=_worker_client()))
    storage["k.mp4"] = b"x"
    storage_assets.record_asset(
        None, pid, kind="video", uri="s3://studio/k.mp4", role="clip", shot_plan_id="s0"
    )
    with pytest.raises(sp.pr.ProductionError, match="without footage: s1"):
        asyncio.run(render.run_render(None, pid, client=_worker_client()))
    storage_assets.record_asset(
        None, pid, kind="video", uri="s3://studio/gone.mp4", role="clip", shot_plan_id="s1"
    )
    with pytest.raises(sp.pr.ProductionError, match="missing from object storage"):
        asyncio.run(render.run_render(None, pid, client=_worker_client()))
    with pytest.raises(sp.pr.ProductionError, match="not in object storage"):
        studio_media.load_bytes(None, "dryrun://x")
    monkeypatch.delenv(render_client.RENDER_URL_ENV, raising=False)
    with pytest.raises(render_client.RenderUnavailable):
        render_client.default_client()
    monkeypatch.setenv(render_client.RENDER_URL_ENV, "http://render/")
    assert render_client.default_client().base_url == "http://render"


def test_http_client_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-api-key") != "k":
            return httpx.Response(401, json={"detail": "key"})
        return httpx.Response(500, text="plain failure")

    keyed = render_client.HttpRenderClient(
        "http://r", api_key="k", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(render_client.RenderFailed, match="plain failure"):
        asyncio.run(keyed.render({}))
    keyless = render_client.HttpRenderClient("http://r", transport=httpx.MockTransport(handler))
    with pytest.raises(render_client.RenderFailed, match="401: key"):
        asyncio.run(keyless.render({}))

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(render_client.RenderUnavailable):
        asyncio.run(
            render_client.HttpRenderClient(
                "http://r", transport=httpx.MockTransport(broken)
            ).render({})
        )


@needs_ffmpeg
def test_render_routes(client, db, storage, media, monkeypatch) -> None:
    monkeypatch.delenv(render_client.RENDER_URL_ENV, raising=False)
    pid = _shot_production(storage, media, platforms=("tiktok",))
    assert client.post(f"/internal/productions/{pid}/render", json={}).status_code == 503
    assert client.post("/internal/productions/missing/render", json={}).status_code == 404
    monkeypatch.setattr(render_client, "default_client", _worker_client)
    done = client.post(f"/internal/productions/{pid}/render", json={"wait": True})
    assert done.status_code == 202 and done.json()["status"] == "in_review", done.text
    status = client.get(f"/internal/productions/{pid}/render").json()
    assert status["running"] is False and status["masters"][0]["passed"]
    listing = client.get(f"/internal/productions/{pid}/masters").json()
    assert listing["status"] == "in_review" and len(listing["masters"]) == 1
    master = listing["masters"][0]
    content = client.get(f"/internal/productions/{pid}/assets/{master['asset_id']}/content")
    assert content.status_code == 200 and content.headers["content-type"] == "video/mp4"
    assert content.content[4:8] == b"ftyp"
    assert client.get(f"/internal/productions/{pid}/assets/nope/content").status_code == 404
    assert (
        client.post(f"/internal/productions/{pid}/review", json={"decision": "maybe"}).status_code
        == 422
    )
    back = client.post(
        f"/internal/productions/{pid}/review", json={"decision": "changes", "notes": "Warmer light"}
    )
    assert back.status_code == 200 and back.json()["status"] == "in_production"
    started = client.post(f"/internal/productions/{pid}/render", json={})
    assert started.status_code == 202 and started.json()["running"] is True
    assert client.get("/internal/productions/missing/render").status_code == 404
    assert client.get("/internal/productions/missing/masters").status_code == 404


def test_render_route_errors(client, db, storage, monkeypatch) -> None:
    monkeypatch.setattr(render_client, "default_client", _worker_client)
    draft = client.post("/internal/productions", json={"title": "Draft"}).json()["production_id"]
    assert (
        client.post(f"/internal/productions/{draft}/render", json={"wait": True}).status_code == 409
    )
    assert client.post(f"/internal/productions/{draft}/render", json={}).status_code == 409
    assert (
        client.post(
            f"/internal/productions/{draft}/review", json={"decision": "approve"}
        ).status_code
        == 409
    )

    async def unavailable(*args, **kwargs):
        raise render_client.RenderUnavailable("down")

    async def failed(*args, **kwargs):
        raise render_client.RenderFailed("bad")

    async def missing(*args, **kwargs):
        raise LookupError("production not found")

    for fake, code in ((unavailable, 503), (failed, 502), (missing, 404)):
        monkeypatch.setattr(render, "run_render", fake)
        assert (
            client.post(f"/internal/productions/{draft}/render", json={"wait": True}).status_code
            == code
        )


def test_asset_content_errors(client, db, storage, monkeypatch) -> None:
    pid = client.post("/internal/productions", json={"title": "P"}).json()["production_id"]
    dry = storage_assets.record_asset(None, pid, kind="image", uri="dryrun://image/x.png")
    assert (
        client.get(f"/internal/productions/{pid}/assets/{dry['asset_id']}/content").status_code
        == 404
    )
    real = storage_assets.record_asset(
        None, pid, kind="image", uri="s3://studio/x.png", mime_type="image/png"
    )

    def down(settings, key, byte_range=None):
        raise RuntimeError("storage down")

    path = f"/internal/productions/{pid}/assets/{real['asset_id']}/content"
    monkeypatch.setattr(object_store, "open_object", down)
    assert client.get(path).status_code == 503
    monkeypatch.setattr(object_store, "open_object", lambda *_args: None)
    assert client.get(path).status_code == 404


def test_asset_content_streams_the_range_a_player_asks_for(client, db, monkeypatch) -> None:
    pid = client.post("/internal/productions", json={"title": "P"}).json()["production_id"]
    asset = storage_assets.record_asset(
        None, pid, kind="video", uri="s3://studio/v.mp4", mime_type="video/mp4"
    )
    asked: list[str | None] = []

    def open_object(settings, key, byte_range=None):
        asked.append(byte_range)
        if byte_range == "bytes=99-":
            raise object_store.RangeNotSatisfiable(8)
        if byte_range:
            return object_store.OpenObject(iter([b"f", b"t"]), 2, "bytes 4-5/8")
        return object_store.OpenObject(iter([b"....", b"ftyp"]), 8, None)

    monkeypatch.setattr(object_store, "open_object", open_object)
    path = f"/internal/productions/{pid}/assets/{asset['asset_id']}/content"
    part = client.get(path, headers={"Range": "bytes=4-5"})
    assert part.status_code == 206 and part.content == b"ft"
    assert part.headers["content-range"] == "bytes 4-5/8"
    whole = client.get(path)
    assert whole.status_code == 200 and whole.content == b"....ftyp"
    assert whole.headers["accept-ranges"] == "bytes" and whole.headers["content-length"] == "8"
    late = client.get(path, headers={"Range": "bytes=99-"})
    assert late.status_code == 416 and late.headers["content-range"] == "bytes */8"
    # Several ranges, or a malformed one, get the whole file.
    assert client.get(path, headers={"Range": "bytes=0-1,4-5"}).status_code == 200
    assert asked == ["bytes=4-5", None, "bytes=99-", None]
