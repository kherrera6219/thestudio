"""Signed C2PA Content Credentials on masters (render worker + provenance record)."""

from __future__ import annotations

import base64
import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

worker = importlib.import_module("render_worker.main")
c2pa_sign = importlib.import_module("render_worker.c2pa_sign")
provenance = importlib.import_module("orchestrator.studio.provenance")
make_cert = importlib.import_module("make_c2pa_cert")

from test_studio_render import media, needs_ffmpeg  # noqa: F401

needs_c2pa = pytest.mark.skipif(c2pa_sign.c2pa is None, reason="c2pa-python is not installed")


@pytest.fixture
def signer(tmp_path, monkeypatch) -> Path:
    assert make_cert.main(["--out", str(tmp_path / "c2pa"), "--days", "30"]) == 0
    monkeypatch.setenv("RENDER_C2PA_CERT_PATH", str(tmp_path / "c2pa" / "chain.pem"))
    monkeypatch.setenv("RENDER_C2PA_KEY_PATH", str(tmp_path / "c2pa" / "key.pem"))
    return tmp_path / "c2pa"


def test_config_reasons(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("RENDER_C2PA_CERT_PATH", str(tmp_path / "none.pem"))
    monkeypatch.setenv("RENDER_C2PA_KEY_PATH", str(tmp_path / "none.pem"))
    cfg = c2pa_sign.config()
    if c2pa_sign.c2pa is not None:
        assert cfg == {**cfg, "enabled": False, "reason": "no signing certificate mounted"}
    monkeypatch.setenv("RENDER_C2PA_ALG", "md5")
    if c2pa_sign.c2pa is not None:
        assert "unsupported" in c2pa_sign.config()["reason"]
    monkeypatch.setattr(c2pa_sign, "c2pa", None)
    assert c2pa_sign.config()["reason"] == "c2pa library not installed"
    out = c2pa_sign.sign_file(tmp_path / "m.mp4", {}, "t")
    assert out == {"signed": False, "reason": "c2pa library not installed"}


def test_manifest_definition_is_generative_and_trimmed() -> None:
    raw = {
        "claim_generator": "theStudio",
        "version": "v1",
        "production_id": "p1",
        "platform": "tiktok",
        "provenance_sha256": "abc",
        "providers": ["gemini", "xai", 3],
        "other": "dropped",
    }
    body = c2pa_sign.manifest_definition(raw, "")
    assert body["title"] == "master.mp4"
    action = body["assertions"][0]["data"]["actions"][0]
    assert action["action"] == "c2pa.created" and action["digitalSourceType"].endswith(
        "trainedAlgorithmicMedia"
    )
    studio = body["assertions"][1]["data"]
    assert studio == {
        "production_id": "p1",
        "platform": "tiktok",
        "provenance_sha256": "abc",
        "providers": ["gemini", "xai", "3"],
        "ai_generated": True,
        "contains_real_footage": False,
    }
    assert (
        "providers"
        not in c2pa_sign.manifest_definition({"providers": "x"}, "t")["assertions"][1]["data"]
    )


def test_cert_script_refuses_to_overwrite(tmp_path) -> None:
    out = tmp_path / "c"
    assert make_cert.main(["--out", str(out)]) == 0
    first = (out / "key.pem").read_bytes()
    assert make_cert.main(["--out", str(out)]) == 1
    assert (out / "key.pem").read_bytes() == first
    assert make_cert.main(["--out", str(out), "--force"]) == 0
    assert (out / "key.pem").read_bytes() != first
    assert (out / "chain.pem").read_text().count("BEGIN CERTIFICATE") == 2


@needs_c2pa
def test_signing_failure_leaves_the_file(tmp_path, signer) -> None:
    master = tmp_path / "m.mp4"
    master.write_bytes(b"not a video")
    out = c2pa_sign.sign_file(master, {}, "t")
    assert out["signed"] is False and out["error"].startswith("C2PA signing failed")
    assert master.read_bytes() == b"not a video"
    assert not (tmp_path / "m.signed.mp4").exists()


@needs_c2pa
@needs_ffmpeg
def test_worker_signs_the_master(media, signer) -> None:
    api = TestClient(worker.app)
    assert api.get("/readyz").json()["c2pa_signing"] is True
    spec = {
        "width": 320,
        "height": 568,
        "fps": 24,
        "clips": [{"name": "silent.mp4", "duration_s": 1}],
        "metadata": {"title": "Signed short", "ai_generated": "true"},
        "c2pa": {"claim_generator": "theStudio", "production_id": "p1", "providers": ["gemini"]},
    }
    inputs = {"silent.mp4": base64.b64encode(media["silent.mp4"]).decode()}
    out = api.post("/render", json={"spec": spec, "inputs": inputs})
    assert out.status_code == 200, out.text
    signing = out.json()["c2pa"]
    assert signing["signed"] is True, signing
    assert signing["validation_state"] in {"Valid", "Trusted"}
    assert signing["trusted"] is False  # a local CA is not on the C2PA trust list
    master = signer / "master.mp4"
    master.write_bytes(base64.b64decode(out.json()["master_b64"]))
    with c2pa_sign.c2pa.Reader(str(master)) as reader:
        assert "trainedAlgorithmicMedia" in reader.json()
    unsigned = api.post(
        "/render", json={"spec": {k: v for k, v in spec.items() if k != "c2pa"}, "inputs": inputs}
    )
    assert unsigned.json()["c2pa"] == {"signed": False, "reason": "no c2pa block in the spec"}


def test_provenance_records_signing() -> None:
    draft = provenance.ingredients_manifest(
        {"production_id": "p1", "title": "T"},
        "tiktok",
        [{"kind": "video", "provider": "gemini"}, {"kind": "music", "provider": "gemini"}],
    )
    tags = provenance.embedded_tags(draft)
    block = provenance.c2pa_block(draft, tags)
    assert (
        block["providers"] == ["gemini"] and block["provenance_sha256"] == tags["provenance_sha256"]
    )
    signed = provenance.final_manifest(
        draft,
        master_sha256="sha256:x",
        embedded=tags,
        c2pa={
            "signed": True,
            "alg": "es256",
            "validation_state": "Valid",
            "trusted": False,
            "failures": ["signingCredential.untrusted"],
            "extra": 1,
        },
    )
    assert signed["c2pa_signed"] is True and "extra" not in signed["c2pa"]
    assert provenance.final_manifest(draft, master_sha256="x", embedded=tags)["c2pa"] == {
        "signed": False
    }

    def issues(record: dict) -> list[str]:
        prov = {
            "manifest_sha256": "m",
            "ai_generated": True,
            "disclosure": {"x": 1},
            "c2pa": record,
        }
        return provenance.check_master(
            {"metadata": {"provenance": prov, "measurements": {"tags": {"ai_generated": "true"}}}}
        )

    assert issues(signed["c2pa"]) == []
    assert issues({"signed": False, "reason": "no signing certificate mounted"}) == []
    assert issues({"signed": False, "error": "C2PA signing failed: boom"}) == [
        "C2PA signing failed: boom"
    ]
    assert issues({"signed": True, "validation_state": "Invalid"}) == [
        "the C2PA signature did not validate"
    ]
