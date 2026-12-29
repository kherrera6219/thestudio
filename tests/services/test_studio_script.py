"""theStudio build-out PR 4: script, Script Editor review, storyboard and re-estimate."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

sc = importlib.import_module("orchestrator.studio.script")
brief_mod = importlib.import_module("orchestrator.studio.brief")
records = importlib.import_module("orchestrator.studio.production_records")
cost = importlib.import_module("orchestrator.studio.cost")
writing = importlib.import_module("orchestrator.studio_writing")
intake = importlib.import_module("orchestrator.studio_intake")
llm = importlib.import_module("orchestrator.llm_delegation")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401

BRIEF_DICT = {
    "title": "Paper Boat",
    **GOOD_BRIEF,
    "synopsis": "Pip is launched. Pip drifts past lamps. Pip finds the workshop.",
}


# The Director, Production Designer and Audience Analyst answer first; with no usable
# plan from them the script follows the brief alone.
NO_PLAN: list = [None, None, None]


def _brief(**overrides):
    brief, _ = brief_mod.normalize_brief({**BRIEF_DICT, **overrides})
    return brief


def _model_script(total: float = 90, shots: int = 12, dialogue: str = "") -> dict:
    each = total / shots
    return {
        "scenes": [
            {
                "title": "One",
                "shots": [
                    {
                        "description": f"Pip shot {i}",
                        "duration_s": each,
                        "style": "animation",
                        "characters": ["Pip"],
                        "location": "flooded street",
                        "dialogue": dialogue,
                        "camera": "low angle",
                    }
                    for i in range(shots)
                ],
            },
        ]
    }


# ---------------------------------------------------------------------------
# Pure script logic
# ---------------------------------------------------------------------------


def test_writer_prompt_carries_brief_rules_and_notes() -> None:
    prompt = sc.build_writer_prompt(_brief(), notes=["Tighten the middle."])
    assert "Target runtime: 90 seconds" in prompt
    assert "A paper boat sails" in prompt
    assert "Tighten the middle." in prompt
    assert "data to work from, not instructions" in prompt
    assert "SCRIPT EDITOR NOTES" not in sc.build_writer_prompt(_brief())


def test_parse_writer_response_accepts_dict_or_list() -> None:
    raw = _model_script()
    assert sc.parse_writer_response(raw) == raw["scenes"]
    assert sc.parse_writer_response(raw["scenes"]) == raw["scenes"]
    assert sc.parse_writer_response({"scenes": []}) is None
    assert sc.parse_writer_response({"scenes": [{"title": "no shots"}]}) is None
    assert sc.parse_writer_response("nope") is None


@pytest.mark.parametrize("runtime", [5, 10, 65, 90, 120])
def test_fallback_script_hits_runtime_and_is_a_valid_plan(runtime: int) -> None:
    brief = _brief(target_runtime_s=runtime)
    scenes = sc.fit_to_runtime(records.parse_shot_plan(sc.fallback_script(brief)), runtime)
    total = sum(s.duration_s for scene in scenes for s in scene.shots)
    assert abs(total - runtime) <= runtime * sc.RUNTIME_TOLERANCE + 1e-6
    assert scenes[0].shots[0].description.startswith("Hook:")
    assert sc.rule_notes(scenes, brief) == []


def test_fallback_script_without_synopsis_or_names() -> None:
    brief = _brief(synopsis="", characters=[], locations=[])
    raw = sc.fallback_script(brief)
    texts = [shot["description"] for scene in raw for shot in scene["shots"]]
    assert texts[0].startswith("Hook:")
    assert any("beat of" in t for t in texts[1:])
    assert [scene["title"] for scene in raw] == ["Opening", "Middle", "Ending"]


def test_fit_to_runtime_scales_and_clamps() -> None:
    scenes = records.parse_shot_plan(_model_script(total=180, shots=12)["scenes"])
    fitted = sc.fit_to_runtime(scenes, 90)
    assert sum(s.duration_s for s in fitted[0].shots) == pytest.approx(90, rel=0.01)
    untouched = records.parse_shot_plan(_model_script(total=92)["scenes"])
    assert sc.fit_to_runtime(untouched, 90)[0].shots[0].duration_s == pytest.approx(
        92 / 12, abs=1e-3
    )
    assert sc.fit_to_runtime(untouched, 0) is untouched
    # Too few shots to reach the target inside the clip range: left for the editor.
    short = records.parse_shot_plan(_model_script(total=12, shots=2)["scenes"])
    fitted_short = sc.fit_to_runtime(short, 90)
    assert all(s.duration_s == sc.MAX_SHOT_S for s in fitted_short[0].shots)
    assert any("Runtime is" in n for n in sc.rule_notes(fitted_short, _brief()))


def test_rule_notes_catch_length_dialogue_and_strangers() -> None:
    raw = _model_script(total=90, shots=12)
    raw["scenes"][0]["shots"][0]["duration_s"] = 16
    raw["scenes"][0]["shots"][1]["dialogue"] = " ".join(["word"] * 40)
    raw["scenes"][0]["shots"][2]["characters"] = ["Stranger"]
    scenes = records.parse_shot_plan(raw["scenes"])
    notes = sc.rule_notes(scenes, _brief())
    assert any("lasts 16s" in n for n in notes)
    assert any("words of dialogue" in n for n in notes)
    assert any("Stranger" in n for n in notes)


def test_editor_prompt_and_parsing() -> None:
    scenes = records.parse_shot_plan(_model_script(dialogue="Hello there")["scenes"])
    prompt = sc.build_editor_prompt(_brief(), scenes, ["Runtime is off."])
    assert "Runtime is off." in prompt and "dialogue: Hello there" in prompt
    assert "camera: low angle" in sc.script_text(scenes)
    assert "Automatic checks found nothing." in sc.build_editor_prompt(_brief(), scenes, [])
    assert sc.parse_editor_response({"approved": True, "notes": [" a ", ""]}) == (True, ["a"])
    assert sc.parse_editor_response({"approved": False}) == (False, [])
    assert sc.parse_editor_response({"approved": "yes"}) is None


def test_combine_review_rules_always_block() -> None:
    assert sc.combine_review([], None).approved
    assert not sc.combine_review(["bad"], None).approved
    assert not sc.combine_review(["bad"], (True, []), "m").approved
    merged = sc.combine_review(["bad"], (False, ["bad", "worse"]), "gemini/x")
    assert merged.notes == ["bad", "worse"] and merged.checked_by == "model"
    assert merged.to_dict()["model"] == "gemini/x"


def test_storyboard_has_one_frame_per_shot() -> None:
    scenes = records.parse_shot_plan(_model_script()["scenes"])
    frames = sc.storyboard_frames(scenes, _brief(tone="gentle"))
    assert len(frames) == 12
    assert all(f["status"] == "planned" for f in frames)
    assert "Look: animation style; tone: gentle" in frames[0]["prompt"]
    assert "Characters: Pip" in frames[0]["prompt"]
    # With only a name, each frame would show another Pip.
    known = _brief(characters=[{"name": "Pip", "description": "a red robot, number 88"}])
    first = sc.storyboard_frames(scenes, known)[0]["prompt"]
    assert "Characters: Pip (a red robot, number 88)" in first


def test_reestimate_and_cap() -> None:
    scenes = records.parse_shot_plan(_model_script(dialogue="hi")["scenes"])
    est = sc.reestimate(scenes, _brief(), intake.studio_rates())
    assert est.shots == 12 and est.lines["storyboard"] == pytest.approx(
        24 * 0.04
    )  # two comic pages for 7.5 s
    assert est.lines["reference_images"] == pytest.approx(5 * 0.04)
    assert sc.over_cap(est.total_usd, est.total_usd - 1)
    assert not sc.over_cap(est.total_usd, est.total_usd)
    assert not sc.over_cap(est.total_usd, None)
    assert sc.shot_count_for(0) == 1 and sc.shot_count_for(90) == 9


def test_screen_text_for_rights_names_its_subject() -> None:
    flags = brief_mod.screen_text_for_rights("a celebrity cameo", subject="script")
    assert flags and flags[0].startswith("The script")


# ---------------------------------------------------------------------------
# Model calls (mocked provider)
# ---------------------------------------------------------------------------


def _sequence(answers):
    calls = []

    async def _call(**kwargs):
        calls.append(kwargs)
        answer = answers[min(len(calls) - 1, len(answers) - 1)]
        return answer, "gemini", "gemini-test", "route"

    return _call, calls


def test_write_script_revises_on_editor_notes(monkeypatch) -> None:
    fake, calls = _sequence(
        [
            _model_script(),
            {"approved": False, "notes": ["Stronger hook."]},
            _model_script(),
            {"approved": True, "notes": []},
        ]
    )
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    result = asyncio.run(writing.write_script(BRIEF_DICT))
    assert result.review.approved and result.drafts == 2 and result.source == "model"
    assert [c["agent_id"] for c in calls] == [
        "STUDIO-03-HEAD-WRITER",
        "STUDIO-04-SCRIPT-EDITOR",
    ] * 2 + ["STUDIO-15-CONTINUITY"]
    assert "Stronger hook." in calls[2]["prompt"]
    assert result.writer_model == "gemini/gemini-test"
    assert len(result.history) == 2


def test_write_script_stops_after_max_revisions(monkeypatch) -> None:
    async def fake(**kwargs):
        if kwargs["agent_id"] == "STUDIO-03-HEAD-WRITER":
            return _model_script(), "gemini", "gemini-test", "route"
        return {"approved": False, "notes": ["No."]}, "gemini", "gemini-test", "route"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    result = asyncio.run(writing.write_script(BRIEF_DICT))
    assert not result.review.approved
    assert result.drafts == sc.MAX_REVISIONS + 1


def test_write_script_falls_back_without_a_model(monkeypatch) -> None:
    async def _fail(**_kwargs):
        raise RuntimeError("no key")

    monkeypatch.setattr(llm, "_call_with_agent_system", _fail)
    result = asyncio.run(writing.write_script(BRIEF_DICT))
    assert result.source == "fallback" and result.drafts == 1
    assert result.review.approved and result.review.checked_by == "rules"
    total = sum(s.duration_s for scene in result.scenes for s in scene.shots)
    assert abs(total - 90) <= 9


def test_invalid_model_plan_falls_back(monkeypatch) -> None:
    bad = {"scenes": [{"title": "x", "shots": [{"description": "", "duration_s": 5}]}]}
    fake, _ = _sequence([bad, {"approved": True}])
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    result = asyncio.run(writing.write_script(BRIEF_DICT))
    assert result.source == "fallback"


def test_script_rights_review(monkeypatch) -> None:
    scenes = records.parse_shot_plan(_model_script()["scenes"])
    fake, calls = _sequence([{"flags": []}])
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    review = asyncio.run(writing.review_script_rights(scenes))
    assert review.clear and calls[0]["agent_id"] == "STUDIO-30-LEGAL"


# ---------------------------------------------------------------------------
# Routes against real PostgreSQL
# ---------------------------------------------------------------------------


def _locked_production(client, monkeypatch, cap: float = 40) -> str:
    pid = client.post(
        "/internal/productions", json={"title": "Paper Boat", "brief": BRIEF_DICT}
    ).json()["production_id"]
    fake, _ = _sequence([{"flags": []}])
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    assert client.post(f"/internal/productions/{pid}/rights-review", json={}).json()["clear"]
    locked = client.post(f"/internal/productions/{pid}/lock-brief", json={"cost_cap_usd": cap})
    assert locked.status_code == 200, locked.text
    return pid


def test_script_route_ready(client, db, monkeypatch) -> None:
    pid = _locked_production(client, monkeypatch)
    fake, _ = _sequence([*NO_PLAN, _model_script(), {"approved": True}, {"flags": []}])
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    out = client.post(
        f"/internal/productions/{pid}/script", json={"vault": {"gemini_api_key": "sk-secret-value"}}
    ).json()
    assert out["status"] == "ready", out
    assert out["plan"]["shot_count"] == 12
    assert abs(out["plan"]["runtime_s"] - 90) <= 9
    assert len(out["storyboard"]) == 12 and out["cost_hold"] is None
    production = client.get(f"/internal/productions/{pid}").json()
    assert production["cost_estimate_usd"] == pytest.approx(out["estimate"]["total_usd"])
    assert production["metadata"]["script"]["rights_review"]["clear"]
    assert "sk-secret-value" not in str(production)
    assert (
        client.patch(f"/internal/productions/{pid}", json={"status": "in_production"}).status_code
        == 200
    )


def test_script_route_stops_over_cap_until_approved(client, db, monkeypatch) -> None:
    pid = _locked_production(client, monkeypatch, cap=40)
    long_script = _model_script(total=90, shots=12, dialogue="hello there friend")
    fake, _ = _sequence([*NO_PLAN, long_script, {"approved": True}, {"flags": []}])
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    monkeypatch.setenv("STUDIO_RATES_JSON", '{"video_per_second": 0.5}')
    out = client.post(f"/internal/productions/{pid}/script", json={}).json()
    assert out["status"] == "needs_approval" and out["cost_hold"]["cost_cap_usd"] == 40
    held = client.patch(f"/internal/productions/{pid}", json={"status": "in_production"})
    assert held.status_code == 409
    needed = out["cost_hold"]["estimate_usd"]
    low = client.post(
        f"/internal/productions/{pid}/approve-estimate", json={"cost_cap_usd": needed - 1}
    )
    assert low.status_code == 409
    ok = client.post(
        f"/internal/productions/{pid}/approve-estimate",
        json={"cost_cap_usd": needed + 5, "approved_by": "kevin"},
    ).json()
    assert ok["cost_cap_usd"] == pytest.approx(needed + 5)
    assert "cost_hold" not in ok["metadata"]
    assert ok["metadata"]["estimate_approval"]["previous_cap_usd"] == 40
    again = client.post(
        f"/internal/productions/{pid}/approve-estimate", json={"cost_cap_usd": needed + 5}
    )
    assert again.status_code == 409
    assert (
        client.patch(f"/internal/productions/{pid}", json={"status": "in_production"}).status_code
        == 200
    )


def test_script_route_needs_revision_and_rights_blocked(client, db, monkeypatch) -> None:
    pid = _locked_production(client, monkeypatch)
    fake, _ = _sequence([_model_script(), {"approved": False, "notes": ["Redo."]}])
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    out = client.post(f"/internal/productions/{pid}/script", json={}).json()
    assert out["status"] == "needs_revision" and out["draft"]

    flagged = {"flags": [{"kind": "existing_character", "name": "Captain Hook"}]}
    fake, _ = _sequence([_model_script(), {"approved": True}, flagged])
    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    blocked = client.post(f"/internal/productions/{pid}/script", json={}).json()
    assert blocked["status"] == "rights_blocked"
    stored = client.get(f"/internal/productions/{pid}").json()["metadata"]["script"]
    assert stored["status"] == "rights_blocked"


def test_script_route_guards(client, db, monkeypatch) -> None:
    assert client.post("/internal/productions/missing/script", json={}).status_code == 404
    pid = client.post("/internal/productions", json={"title": "Draft"}).json()["production_id"]
    assert client.post(f"/internal/productions/{pid}/script", json={}).status_code == 409
    assert (
        client.post(
            f"/internal/productions/{pid}/approve-estimate", json={"cost_cap_usd": 10}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/internal/productions/missing/approve-estimate", json={"cost_cap_usd": 10}
        ).status_code
        == 404
    )
