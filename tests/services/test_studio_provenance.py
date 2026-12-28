"""theStudio build-out PR 8b: provenance and AI labels."""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

prov = importlib.import_module("orchestrator.studio.provenance")
timeline = importlib.import_module("render_worker.timeline")
measure = importlib.import_module("render_worker.measure")
gen = importlib.import_module("orchestrator.studio_generation")
mp = importlib.import_module("orchestrator.studio.media_providers")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
studio_render = importlib.import_module("orchestrator.studio_render")
studio_screening = importlib.import_module("orchestrator.studio_screening")
llm = importlib.import_module("orchestrator.llm_delegation")
studio_shoot = importlib.import_module("orchestrator.studio_shoot")

from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_qc import _Studio
from test_studio_shoot import _locked, _Provider, _registry, storage  # noqa: F401


def test_asset_provenance_and_disclosures() -> None:
    record = prov.asset_provenance("gemini", "veo", prompt="a boat", generated_at="t")
    assert record["ai_generated"]
    assert record["terms_url"] == "https://ai.google.dev/gemini-api/terms"
    assert record["terms_checked_on"] == "2026-12-20" and record["prompt_sha256"].startswith(
        "sha256:"
    )
    assert prov.asset_provenance("other", "m")["terms_url"] == ""
    assert prov.disclosure_for("shorts")["label"] == "AI use"
    assert prov.disclosure_for("tiktok")["label"] == "AI-generated content"
    assert prov.disclosure_for("reels")["label"] == "AI info"
    assert prov.disclosure_for("film")["platform"] == "film_master"
    for key in ("youtube", "facebook", "facebook_reels"):
        assert prov.disclosure_for(key)["how"]


def test_manifest_tags_and_checks(monkeypatch) -> None:
    sources = [
        {
            "asset_id": "a1",
            "kind": "video",
            "role": "clip",
            "shot_id": "s1",
            "provider": "gemini",
            "model": "veo",
            "content_digest": "sha256:1",
            "metadata": {},
        },
        {
            "asset_id": "a2",
            "kind": "image",
            "role": "character_ref",
            "provider": None,
            "model": None,
            "metadata": {
                "provenance": {
                    "provider": "gemini",
                    "model": "imagen",
                    "terms_url": "u",
                    "terms_checked_on": "d",
                }
            },
        },
    ]
    draft = prov.ingredients_manifest(
        {"production_id": "p", "title": "Paper Boat"}, "tiktok", sources
    )
    assert draft["ai_generated"] and not draft["contains_real_footage"] and not draft["c2pa_signed"]
    assert draft["ingredients"][1] == {
        "asset_id": "a2",
        "kind": "image",
        "role": "character_ref",
        "shot_id": None,
        "provider": "gemini",
        "model": "imagen",
        "terms_url": "u",
        "terms_checked_on": "d",
        "content_digest": None,
    }
    assert prov.manifest_digest(draft) == prov.manifest_digest(json.loads(json.dumps(draft)))
    tags = prov.embedded_tags(draft)
    assert tags["ai_generated"] == "true" and tags["provenance_sha256"] in tags["comment"]
    final = prov.final_manifest(draft, master_sha256="sha256:m", embedded=tags, created_at="t")
    assert (
        final["ingredients_sha256"] == prov.manifest_digest(draft)
        and final["master_sha256"] == "sha256:m"
    )
    good = {
        "metadata": {
            "provenance": {
                "manifest_sha256": "x",
                "ai_generated": True,
                "disclosure": draft["disclosure"],
                "ingredients": draft["ingredients"],
            },
            "measurements": {"tags": {"ai_generated": "TRUE"}},
        }
    }
    assert prov.check_master(good) == []
    assert len(prov.check_master({})) == 4
    bad = {
        "metadata": {
            "provenance": {**good["metadata"]["provenance"], "ingredients": [{"provider": ""}]},
            "measurements": {"tags": {}},
        }
    }
    assert prov.check_master(bad) == [
        "the file does not carry the ai_generated tag",
        "an ingredient has no provider",
    ]


def test_generation_metadata_carries_provenance() -> None:
    result = mp.MediaResult(mp.MediaKind.IMAGE, "gemini", "imagen", "dryrun://x.png", None, 0.04)
    generation = gen.Generation(result=result, prompt="boat", final_prompt="boat, calm")
    meta = gen.asset_metadata(generation)
    assert meta["provenance"]["model"] == "imagen"
    assert meta["provenance"]["prompt_sha256"] == prov.sha256_text("boat, calm")


def test_worker_tags() -> None:
    raw = {
        "width": 64,
        "height": 64,
        "clips": [{"name": "a.mp4", "duration_s": 1}],
        "metadata": {"title": "T", "comment": "line\none\x00", "ai_generated": "true"},
    }
    spec = timeline.parse_spec(raw)
    assert spec.tags == {"title": "T", "comment": "line one", "ai_generated": "true"}
    argv = timeline.build_command(spec, inputs_dir="i", output_path="o")
    assert "ai_generated=true" in argv and "+faststart+use_metadata_tags" in argv
    assert argv[argv.index("-map_metadata") + 1] == "-1"
    for bad in ({"Bad Key": "x"}, ["x"], {f"k{i}": "v" for i in range(13)}):
        with pytest.raises(timeline.SpecError):
            timeline.parse_spec({**raw, "metadata": bad})
    probe = measure.parse_probe('{"streams":[],"format":{"tags":{"AI_GENERATED":"true"}}}')
    assert probe["tags"] == {"ai_generated": "true"}
    assert measure.parse_probe('{"format":{"tags":"x"}}')["tags"] == {}


def test_render_records_provenance_and_approval_needs_it(db, storage, monkeypatch) -> None:
    studio = _Studio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    asyncio.run(studio_shoot.run_shoot(None, pid, {}, registry=_registry(_Provider())))
    report = asyncio.run(studio_render.run_render(None, pid, client=studio))
    assert report["status"] == "in_review", report
    master = storage_assets.list_assets(None, pid, kind="master")[0]
    record = master["metadata"]["provenance"]
    assert record["ai_generated"] and record["disclosure"]["label"] == "AI-generated content"
    kinds = {i["role"] for i in record["ingredients"]}
    assert {"clip", "character_ref", "location_ref"} <= kinds
    key = record["manifest_uri"].split("/", 3)[3]
    manifest = json.loads(storage[key])
    assert manifest["master_sha256"] == master["content_digest"]
    assert prov.manifest_digest(manifest) == record["manifest_sha256"]
    done = studio_screening.record_review(None, pid, decision="approve")
    assert done["status"] == "delivered"


def test_approval_refuses_masters_without_provenance(db, storage, monkeypatch, client) -> None:
    pid = _locked(db)
    sp.update_production(None, pid, status="in_production")
    sp.update_production(None, pid, status="in_review")
    with pytest.raises(sp.pr.ProductionError, match="no master"):
        studio_screening.record_review(None, pid, decision="approve")
    storage_assets.record_asset(
        None,
        pid,
        kind="master",
        uri="s3://studio/m.mp4",
        role="tiktok",
        metadata={"measurements": {"tags": {}}},
    )
    with pytest.raises(sp.pr.ProductionError, match="tiktok master is not ready"):
        studio_screening.record_review(None, pid, decision="approve")
    assert (
        client.post(f"/internal/productions/{pid}/review", json={"decision": "approve"}).status_code
        == 409
    )
    master = storage_assets.list_assets(None, pid, kind="master")[0]
    assert (
        client.get(
            f"/internal/productions/{pid}/masters/{master['asset_id']}/provenance"
        ).status_code
        == 404
    )


def test_provenance_route(client, db, storage, monkeypatch) -> None:
    studio = _Studio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    asyncio.run(studio_shoot.run_shoot(None, pid, {}, registry=_registry(_Provider())))
    asyncio.run(studio_render.run_render(None, pid, client=studio))
    master = storage_assets.list_assets(None, pid, kind="master")[0]
    out = client.get(f"/internal/productions/{pid}/masters/{master['asset_id']}/provenance")
    assert out.status_code == 200 and out.json()["manifest"]["spec"] == prov.MANIFEST_SPEC
    key = master["metadata"]["provenance"]["manifest_uri"].split("/", 3)[3]
    storage.pop(key)
    assert (
        client.get(
            f"/internal/productions/{pid}/masters/{master['asset_id']}/provenance"
        ).status_code
        == 404
    )

    def down(settings, key):
        raise RuntimeError("down")

    monkeypatch.setattr(importlib.import_module("orchestrator.object_store"), "get_object", down)
    assert (
        client.get(
            f"/internal/productions/{pid}/masters/{master['asset_id']}/provenance"
        ).status_code
        == 503
    )
