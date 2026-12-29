"""Narration: voice-over lines from the script, a narrator pass, and the mix."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

narration = importlib.import_module("orchestrator.studio.narration")
script = importlib.import_module("orchestrator.studio.script")
shoot_plan = importlib.import_module("orchestrator.studio.shoot")
edit = importlib.import_module("orchestrator.studio.edit")
records = importlib.import_module("orchestrator.studio.production_records")
platform_specs = importlib.import_module("orchestrator.studio.platform_specs")
brief_mod = importlib.import_module("orchestrator.studio.brief")
mp = importlib.import_module("orchestrator.studio.media_providers")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
spend = importlib.import_module("orchestrator.storage_spend")
studio_narration = importlib.import_module("orchestrator.studio_narration")

from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_shoot import (  # noqa: F401
    BRIEF,
    _locked,
    _plan,
    _Provider,
    _registry,
    legal_clear,
    storage,
)


def _brief(**overrides):
    return brief_mod.normalize_brief({"title": "Paper Boat", **BRIEF, **overrides})[0]


def _narrated_plan() -> list[dict]:
    plan = _plan()
    for index, shot in enumerate(plan[0]["shots"]):
        shot["dialogue"] = ""
        if index != 3:
            shot["narration"] = f"Line {index}: the boat keeps going."
    return plan


# --- rules (pure) -----------------------------------------------------------------


def test_narrator_voice_and_jobs() -> None:
    assert narration.narrator_voice({"narrator_voice": "kore"}) == "Kore"
    assert narration.narrator_voice({"narrator_voice": "Somebody"}) == narration.DEFAULT_VOICE
    assert narration.narrator_voice(None) == narration.DEFAULT_VOICE
    plan = [
        {
            "shots": [
                {"id": "a", "narration": "One two three four five.", "duration_s": 4},
                {"id": "b", "narration": "  "},
                {"id": "c", "narration": "Gone.", "status": "rejected"},
                {"id": "d", "narration": "Done already."},
            ]
        }
    ]
    jobs = narration.narration_jobs(plan, _brief(tone="calm", audience="kids"), {"d"}, voice="Kore")
    assert [j.shot_id for j in jobs] == ["a"]
    assert jobs[0].text == "One two three four five."
    assert "for kids" in jobs[0].delivery and "calm" in jobs[0].delivery
    assert jobs[0].duration_s == 2.0 and jobs[0].voice == "Kore"
    assert narration.runs_long(5.0, 4.0) and not narration.runs_long(4.4, 4.0)
    assert not narration.runs_long(None, 4.0)


def test_script_carries_narration() -> None:
    explainer = _brief(content_type="explainer")
    assert script.is_narrated(explainer) and not script.is_narrated(_brief())
    prompt = script.build_writer_prompt(explainer)
    assert '"narration": str' in prompt and "This piece is narrated" in prompt
    assert "only where a narrator helps" in script.build_writer_prompt(_brief())
    scenes = records.parse_shot_plan(_narrated_plan())
    assert scenes[0].shots[0].narration.startswith("Line 0")
    assert "narration: Line 0" in script.script_text(scenes)
    long = records.parse_shot_plan(
        [{"shots": [{"id": "x", "description": "d", "duration_s": 2, "narration": "word " * 20}]}]
    )
    assert any("words of narration" in n for n in script.rule_notes(long, explainer))
    silent = records.parse_shot_plan(
        [{"shots": [{"id": "x", "description": "d", "duration_s": 4}]}]
    )
    assert any("is narrated" in n for n in script.rule_notes(silent, explainer))
    fallback = script.fallback_script(_brief(content_type="faceless_channel", target_runtime_s=30))
    lines = [s.get("narration") for scene in fallback for s in scene["shots"]]
    assert lines and all(lines)


def test_fit_words_and_silent_clip_prompt() -> None:
    assert script.fit_words("a b c d e f g h i j k", 2) == "a b c d e"
    shot = {"description": "Pip sails", "narration": "Pip sets off."}
    assert "No one speaks on screen" in shoot_plan.shot_prompt(shot, _brief())
    assert "No music" in shoot_plan.shot_prompt(shot, _brief())
    spoken = {**shot, "dialogue": "Hi"}
    assert "No one speaks" not in shoot_plan.shot_prompt(spoken, _brief())


def test_render_ducks_the_score_and_captions_narration() -> None:
    plan = [{"shots": [{"id": "s0", "duration_s": 4, "narration": "The boat sets off."}]}]
    assets = [
        {
            "asset_id": "a0",
            "shot_id": "s0",
            "kind": "video",
            "role": "clip",
            "uri": "s3://b/a0.mp4",
            "duration_s": 8,
            "created_at": "1",
        }
    ]
    cut = edit.build_cut(plan, assets)
    assert edit.caption_cues(cut)[0]["text"] == "The boat sets off."
    platform = platform_specs.get_platform_spec("youtube")
    music = {"asset_id": "m", "uri": "s3://b/m.wav"}
    line = {
        "asset_id": "v",
        "uri": "s3://b/v.wav",
        "shot_id": "s0",
        "kind": "voice",
        "role": "narration",
    }
    narrated = edit.render_spec(cut, platform, cues=[], music=music, voice=[line])
    # The score is lower only while the narrator speaks.
    assert narrated["music"]["quiet"] == [{"start_s": 0.0, "end_s": 4.0}]
    assert narrated["music"]["quiet_db"] == -24 and narrated["voice"][0]["name"] == "v.wav"
    level = edit.render_spec(cut, platform, cues=[], music=music, voice=[line], duck=False)
    assert level["music"]["gain_db"] == -22 and "quiet" not in level["music"]
    plain = edit.render_spec(cut, platform, cues=[], music=music, voice=[])
    assert plain["music"]["gain_db"] == -16


# --- the pass against real PostgreSQL --------------------------------------------


def test_narration_pass_makes_each_line_once(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = sp.create_production(
        None, title="Paper Boat", brief={**BRIEF, "narrator_voice": "Puck"}, target_runtime_s=90.0
    )["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=10, cost_cap_usd=40)
    storage_shots.replace_shot_plan(None, pid, _narrated_plan())
    assert storage_shots.get_shot_plan(None, pid)[0]["shots"][0]["narration"].startswith("Line 0")
    provider = _Provider(cost=0.1)
    report = asyncio.run(
        studio_narration.run_narration(None, pid, {}, registry=_registry(provider))
    )
    assert report["status"] == "complete" and report["lines_made"] == 3, report
    assert report["voice"] == "Puck" and report["spent_usd"] == pytest.approx(0.3)
    voices = [r for r in provider.requests if r.kind is mp.MediaKind.VOICE]
    assert {r.options["voice"] for r in voices} == {"Puck"}
    lines = storage_assets.list_assets(None, pid, kind="voice")
    assert {a["shot_id"] for a in lines} == {"s0", "s1", "s2"}
    assert all(a["role"] == "narration" and a["metadata"]["text"] for a in lines)
    again = asyncio.run(
        studio_narration.run_narration(None, pid, {}, registry=_registry(_Provider()))
    )
    assert again["lines_existing"] == 3 and again["lines_made"] == 0
    with pytest.raises(LookupError):
        asyncio.run(
            studio_narration.run_narration(None, "missing", {}, registry=_registry(provider))
        )


def test_narration_problems_are_reported(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)

    class _VideoOnly(_Provider):
        kinds = frozenset({mp.MediaKind.VIDEO, mp.MediaKind.IMAGE})

    pid = _locked(db)
    storage_shots.replace_shot_plan(None, pid, _narrated_plan())
    bare = asyncio.run(
        studio_narration.run_narration(None, pid, {}, registry=_registry(_VideoOnly()))
    )
    assert bare["status"] == "incomplete"
    assert bare["problems"][0]["reason"] == "no voice provider"
    troubled = _Provider(refuse=["Line 1"])
    report = asyncio.run(
        studio_narration.run_narration(None, pid, {}, registry=_registry(troubled))
    )
    assert report["status"] == "incomplete" and report["lines_made"] == 2
    assert [p["reason"] for p in report["problems"]] == ["refused"]
    unnarrated = _locked(db)
    none = asyncio.run(
        studio_narration.run_narration(None, unnarrated, {}, registry=_registry(_VideoOnly()))
    )
    assert none["status"] == "complete" and none["lines_planned"] == 0


def test_production_run_stops_when_narration_is_missing(db, storage, monkeypatch) -> None:
    from test_studio_qc import _Studio, llm, studio_qc

    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    studio = _Studio({})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    storage_shots.replace_shot_plan(None, pid, _narrated_plan())
    report = asyncio.run(
        studio_qc.run_production(
            None, pid, {}, registry=_registry(_Provider(refuse=["Line 2"])), client=studio
        )
    )
    assert report["status"] == "needs_decision" and "render" not in report, report
    assert studio.renders == 2, "only the draft, without and with narration; no master"
    assert report["narration"]["lines_made"] == 2
    fixed = asyncio.run(
        studio_qc.run_production(None, pid, {}, registry=_registry(_Provider()), client=studio)
    )
    assert fixed["status"] == "in_review" and fixed["narration"]["lines_made"] == 1, fixed
