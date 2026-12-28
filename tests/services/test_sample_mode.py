"""The parts of the free sample mode, one by one. The whole path is test_idea_to_master.py."""

from __future__ import annotations

import ast
import asyncio
import base64
import importlib
import inspect
import io
import shutil
import wave
import zlib
from pathlib import Path
from typing import Any

import pytest
import test_idea_to_master as whole_path
from fastapi import HTTPException
from fastapi.testclient import TestClient

worker = importlib.import_module("render_worker.main")
tools = importlib.import_module("render_worker.tools")
worker_clip = importlib.import_module("render_worker.sample_clip")
samples = importlib.import_module("orchestrator.studio.sample_media")
script = importlib.import_module("orchestrator.studio.sample_script")
media = importlib.import_module("orchestrator.studio.media_providers")
generation = importlib.import_module("orchestrator.studio_generation")
intake = importlib.import_module("orchestrator.studio_intake")
qc = importlib.import_module("orchestrator.studio_qc")
sample_mode = importlib.import_module("orchestrator.sample_mode")
delegation = importlib.import_module("orchestrator.llm_delegation")
providers = importlib.import_module("orchestrator.llm_delegation.providers")
library = importlib.import_module("orchestrator.routes.productions.library")

SEED = samples.seed_for("a quiet harbor")
CLIP = {"seed": SEED, "duration_s": 1.0, "aspect_ratio": "9:16"}
KEY = {"x-api-key": "worker-key"}


@pytest.fixture
def sample(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "sample")


@pytest.fixture
def clips(monkeypatch) -> TestClient:
    monkeypatch.setenv("RENDER_WORKER_API_KEY", "worker-key")
    monkeypatch.setenv("RENDER_SAMPLE_CLIPS", "1")
    return TestClient(worker.app)


def test_clip_needs_the_key_and_the_switch(clips, monkeypatch) -> None:
    assert clips.post("/sample-clip", json=CLIP).status_code == 401
    assert clips.post("/sample-clip", json=CLIP, headers={"x-api-key": "no"}).status_code == 401
    monkeypatch.delenv("RENDER_SAMPLE_CLIPS")
    off = clips.post("/sample-clip", json=CLIP, headers=KEY)
    assert off.status_code == 404
    assert "RENDER_SAMPLE_CLIPS=1" in off.json()["detail"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"seed": "a robot at sea"},
        {"seed": SEED[:-1] + "'"},
        {"duration_s": 0.5},
        {"duration_s": 15.5},
        {"aspect_ratio": "4:3"},
    ],
)
def test_clip_refuses_anything_but_a_digest_a_length_and_a_shape(clips, monkeypatch, wrong) -> None:
    monkeypatch.setattr(tools, "run_tool", lambda *a, **k: pytest.fail("FFmpeg ran"))
    monkeypatch.setattr(worker, "_require_tools", lambda: None)
    assert clips.post("/sample-clip", json=CLIP | wrong, headers=KEY).status_code == 422


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg is missing")
def test_the_same_request_gives_the_same_clip(clips) -> None:
    first, second, other = (
        clips.post("/sample-clip", json=CLIP | change, headers=KEY).json()
        for change in ({}, {}, {"seed": samples.seed_for("a loud harbor")})
    )
    assert (first["width"], first["height"], first["mime_type"]) == (360, 640, "video/mp4")
    assert base64.b64decode(first["clip_b64"])[4:8] == b"ftyp"
    assert first["clip_b64"] == second["clip_b64"] != other["clip_b64"]


def test_worker_and_studio_agree_on_shapes_and_lengths() -> None:
    assert worker_clip.FRAME_SIZES == samples.FRAME_SIZES
    assert worker_clip.MAX_S == media.SampleProvider.MAX_CLIP_S


def _made(kind: Any, prompt: str = "a kite", **fields: Any) -> tuple[Any, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    async def make_clip(clip: dict[str, Any]) -> bytes:
        sent.append(clip)
        return b"clip"

    request = media.MediaRequest(kind=kind, prompt=prompt, **fields)
    return asyncio.run(media.SampleProvider(make_clip).generate(request)), sent


def test_provider_sends_the_worker_a_digest_and_never_the_words() -> None:
    result, sent = _made(media.MediaKind.VIDEO, "a kite named Zephyr", duration_s=99)
    assert set(sent[0]) == {"seed", "duration_s", "aspect_ratio"}
    assert sent[0]["duration_s"] == 15.0
    assert "Zephyr" not in str(sent)
    assert result.provider == "sample" and result.cost_usd == 0
    assert result.metadata["sample"] is True


@pytest.mark.parametrize("shape", list(samples.FRAME_SIZES))
def test_picture_is_a_valid_png_that_says_sample(shape) -> None:
    result, sent = _made(media.MediaKind.IMAGE, aspect_ratio=shape)
    body, chunks, at = result.content, {}, 8
    assert not sent and body[:8] == b"\x89PNG\r\n\x1a\n"
    while at < len(body):
        size = int.from_bytes(body[at : at + 4])
        kind, data = body[at + 4 : at + 8], body[at + 8 : at + 8 + size]
        assert int.from_bytes(body[at + 8 + size : at + 12 + size]) == zlib.crc32(kind + data)
        chunks[kind] = data
        at += 12 + size
    width, height = samples.FRAME_SIZES[shape]
    pixels = zlib.decompress(chunks[b"IDAT"])
    assert len(pixels) == height * (1 + 3 * width)
    assert chunks[b"tEXt"] == b"Comment\x00SAMPLE"
    middle = (height // 2) * (1 + 3 * width)
    assert b"\xff\xff\xff" * 5 in pixels[middle : middle + 1 + 3 * width]


@pytest.mark.parametrize("kind", ["voice", "music", "sfx"])
def test_sound_is_a_real_wav_of_the_asked_length(kind) -> None:
    first, _ = _made(media.MediaKind(kind), duration_s=2.5)
    again, _ = _made(media.MediaKind(kind), duration_s=2.5)
    assert first.content == again.content
    with wave.open(io.BytesIO(first.content)) as sound:
        assert sound.getnframes() / sound.getframerate() == pytest.approx(2.5)
        assert any(sound.readframes(100))


def test_every_studio_model_call_has_a_script() -> None:
    asked = {
        node.value
        for path in Path(inspect.getfile(intake)).parent.glob("*.py")
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(call, ast.Call)
        for node in [*call.args, *(word.value for word in call.keywords)]
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith("studio ")
        and node.value.strip() != "studio"
    }
    assert len(asked) > 15
    assert asked <= set(script.SCRIPTS)


@pytest.mark.parametrize(
    ("role", "job"),
    [
        ("STUDIO-01-PRODUCER", "studio something new"),
        ("STUDIO-30-LEGAL", "studio producer intake"),
        ("", "studio producer intake"),
    ],
)
def test_a_role_without_a_script_stops_the_run(sample, role, job) -> None:
    with pytest.raises(sample_mode.SampleScriptMissing, match="no scripted answer"):
        script.answer(role, job, "")


def test_a_missing_script_is_not_hidden_by_the_fallback(sample) -> None:
    with pytest.raises(sample_mode.SampleScriptMissing):
        asyncio.run(intake._call_json("STUDIO-01-PRODUCER", "Hello", "studio something new"))


@pytest.mark.parametrize(("mode", "backend"), [("gemini", "sample"), ("sample", "gemini")])
def test_scripts_and_models_never_stand_in_for_each_other(monkeypatch, mode, backend) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", mode)

    async def called(*_args: Any, **_kwargs: Any) -> None:
        pytest.fail("the wrong side answered")

    monkeypatch.setattr(delegation, "_call_sample", called)
    monkeypatch.setattr(delegation, "_call_gemini", called)
    with pytest.raises(sample_mode.MixedModes):
        asyncio.run(
            providers._call_provider(
                provider=backend,
                model="scripted",
                prompt="Hello",
                call_context="studio producer intake",
            )
        )


def test_roles_use_the_scripts_only_in_sample_mode(monkeypatch) -> None:
    for mode in ("gemini", "dry-run"):
        monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", mode)
        assert delegation._agent_recommendation("STUDIO-01-PRODUCER")["provider"] != "sample"
        assert intake.studio_rates().video_per_second > 0
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "sample")
    assert delegation._agent_recommendation("STUDIO-01-PRODUCER")["provider"] == "sample"
    assert intake.studio_rates().video_per_second == 0


def test_settings_show_the_sample_provider(sample) -> None:
    shown = generation.providers_snapshot()
    assert shown["provider"] == "sample"
    assert set(shown["models"].values()) == {"test-pattern"}


def test_dry_run_still_makes_placeholders(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    result = asyncio.run(
        generation.registry_for({}).generate(
            media.MediaRequest(kind=media.MediaKind.IMAGE, prompt="a kite")
        )
    )
    assert result.provider == "dry-run" and result.content is None
    assert not sample_mode.active()


def test_free_media_waits_for_no_reviewer(monkeypatch) -> None:
    for name in ("STUDIO_ALLOW_PHRASE_ONLY_PROMPTS", "STUDIO_ALLOW_UNREVIEWED_QC"):
        monkeypatch.delenv(name, raising=False)
    for mode, free in (("sample", True), ("dry-run", True), ("gemini", False)):
        monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", mode)
        assert generation.phrase_only_allowed() is free
        assert qc.unreviewed_allowed() is free


@pytest.mark.parametrize("value", ["", "0", "false", "no"])
def test_a_sample_film_is_not_delivered_unless_allowed(monkeypatch, value) -> None:
    monkeypatch.setenv("STUDIO_ALLOW_SAMPLE_APPROVAL", value)
    with pytest.raises(Exception, match="cannot be approved or delivered"):
        sample_mode.check_delivery({"sample": True})
    sample_mode.check_delivery({})
    monkeypatch.setenv("STUDIO_ALLOW_SAMPLE_APPROVAL", "1")
    sample_mode.check_delivery({"sample": True})


def test_the_benchmark_does_not_score_scripts(sample) -> None:
    run = library.run_studio_benchmark
    blanks = dict.fromkeys(inspect.signature(run).parameters)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(run(**blanks))
    assert refused.value.status_code == 409


def test_ci_fails_rather_than_skips_without_ffmpeg(monkeypatch) -> None:
    check = whole_path._real_tools
    check = getattr(check, "__wrapped__", None) or check._get_wrapped_function()

    class Request:
        def getfixturevalue(self, name: str) -> str:
            return name

    monkeypatch.setattr(whole_path.shutil, "which", lambda _name: None)
    monkeypatch.setenv("CI", "true")
    with pytest.raises(pytest.fail.Exception, match="FFmpeg is missing"):
        check(Request())
    monkeypatch.delenv("CI")
    with pytest.raises(pytest.skip.Exception):
        check(Request())
