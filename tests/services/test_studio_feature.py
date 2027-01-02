"""theStudio build-out PR 13: features written act by act, per-act screenings and the trailer."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

feature = importlib.import_module("orchestrator.studio.feature")
episode = importlib.import_module("orchestrator.studio.episode")
edit = importlib.import_module("orchestrator.studio.edit")
brief_mod = importlib.import_module("orchestrator.studio.brief")
records = importlib.import_module("orchestrator.studio.production_records")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
writing = importlib.import_module("orchestrator.studio_writing")
render = importlib.import_module("orchestrator.studio_render")
llm = importlib.import_module("orchestrator.llm_delegation")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401
from test_studio_qc import _Studio
from test_studio_shoot import storage  # noqa: F401

FEATURE = {
    **GOOD_BRIEF,
    "tier": "feature",
    "target_runtime_s": 1800,
    "synopsis": "Pip is folded. Pip is launched. Pip drifts. A storm hits. Pip sinks. "
    "A gull helps. Pip finds the workshop. Pip is home.",
    "platforms": ["youtube", "tiktok"],
}
ACTS = ("Setup", "Storm", "Home")


def _brief(**overrides):
    return brief_mod.normalize_brief({"title": "Paper Boat", **FEATURE, **overrides})[0]


def _item(sid: str, seconds: float, still: bool = False) -> edit.CutItem:
    return edit.CutItem(sid, f"a-{sid}", f"s3://studio/{sid}.mp4", seconds, still=still)


def _plan(scores: dict[str, float] | None = None) -> list[dict]:
    scores = scores or {}
    plan = []
    n = 0
    for a, act in enumerate(ACTS):
        for q in range(2):
            shots = []
            for _ in range(3):
                sid = f"s{n}"
                shots.append(
                    {
                        "id": sid,
                        "description": f"Pip {act.lower()} {n}",
                        "duration_s": 6,
                        "characters": ["Pip"],
                        "location": "flooded street",
                        "metadata": {"qc": {"overall": scores.get(sid, 5)}},
                    }
                )
                n += 1
            plan.append(
                {
                    "id": f"sc{a}{q}",
                    "title": f"{act} {q}",
                    "act": act,
                    "chapter": f"{act} part {q + 1}",
                    "shots": shots,
                }
            )
    return plan


def _cut(plan) -> edit.Cut:
    return edit.Cut(items=[_item(s["id"], s["duration_s"]) for sc in plan for s in sc["shots"]])


# ---------------------------------------------------------------------------
# Writing act by act (pure)
# ---------------------------------------------------------------------------


def test_uses_acts_and_sequence_counts() -> None:
    assert feature.uses_acts(_brief())
    assert feature.uses_acts(_brief(tier="episode", target_runtime_s=2400))
    assert not feature.uses_acts(_brief(tier="episode", target_runtime_s=600))
    assert feature.sequence_count(0) == 1 and feature.sequence_count(900) == 6
    assert feature.sequence_count(10**6) == feature.MAX_SEQUENCES_PER_ACT
    assert feature.start_share(1) == 0 and feature.start_share(3) == 0.75


def test_act_outline_prompt_and_parse() -> None:
    prompt = feature.build_act_outline_prompt(_brief())
    assert "3 to 5 acts" in prompt and "1800 seconds" in prompt and "Paper Boat" in prompt
    parsed = feature.parse_act_outline(
        {
            "acts": [
                {
                    "title": "Setup",
                    "summary": "fold",
                    "runtime_s": 1,
                    "sequences": [
                        {"title": "Fold", "runtime_s": 1},
                        {"title": "Launch", "runtime_s": 1},
                    ],
                },
                {"title": "Storm", "runtime_s": 2, "sequences": []},
                {"title": "Home", "runtime_s": "bad", "sequences": [{"title": "  "}, "x"]},
                {"title": ""},
            ]
        },
        1800,
    )
    assert [a.title for a in parsed] == ["Setup", "Storm", "Home"]
    assert [a.runtime_s for a in parsed] == [600.0, 1200.0, 0.0]
    assert [s.title for s in parsed[0].sequences] == ["Fold", "Launch"]
    assert parsed[0].sequences[0].runtime_s == pytest.approx(parsed[0].runtime_s / 2)
    assert parsed[1].sequences[0].title == "Storm"  # an act without sequences is one sequence
    assert parsed[0].to_dict()["sequences"][1]["title"] == "Launch"
    assert feature.parse_act_outline({"acts": [{"title": "One"}]}, 1800) is None
    assert feature.parse_act_outline("nope", 1800) is None
    assert feature.parse_act_outline([{"title": t} for t in "abcdefg"], 1800)[-1].title == "e"


def test_fallback_outline_follows_three_acts() -> None:
    acts = feature.fallback_act_outline(_brief())
    assert [a.title for a in acts] == ["Act One", "Act Two", "Act Three"]
    assert [a.runtime_s for a in acts] == [450.0, 900.0, 450.0]
    assert len(acts[1].sequences) == 6 and acts[1].sequences[0].title == "Act Two, part 1"
    assert "folded" in acts[0].summary and "home" in acts[2].summary
    bare = feature.fallback_act_outline(_brief(synopsis="", target_runtime_s=120))
    assert bare[0].sequences[0].title == "Act One" and "of:" in bare[0].sequences[0].summary
    flat = feature.flatten(acts)
    assert flat[0]["act"] == "Act One" and flat[-1]["act_number"] == 3
    assert len(flat) == sum(len(a.sequences) for a in acts)


def test_sequence_context_and_tags() -> None:
    acts = feature.fallback_act_outline(_brief())
    lines = feature.sequence_context(acts, 1, 2)
    assert "sequence 3 of 6 in act 2 of 3" in lines[0] and "Act Two, part 3" in lines[0]
    tagged = feature.tag_sequence(
        [{"title": "S", "shots": [{"description": "x", "duration_s": 4}, "junk"]}],
        1,
        2,
        "Act Two",
        "Storm",
    )
    assert tagged[0]["id"] == "a2-q03-sc01" and tagged[0]["act"] == "Act Two"
    assert tagged[0]["chapter"] == "Storm" and tagged[0]["shots"][0]["id"] == "a2-q03-sc01-sh01"
    scenes = records.parse_shot_plan(tagged)
    assert scenes[0].act == "Act Two"
    rows = records.scene_rows("p1", scenes)
    assert rows[0][4] == {"chapter": "Storm", "act": "Act Two"}


def _script(seconds: float, count: int = 12) -> dict:
    return {
        "scenes": [
            {
                "title": "Beat",
                "shots": [
                    {
                        "description": f"Pip moment {i}",
                        "duration_s": seconds / count,
                        "style": "animation",
                        "characters": ["Pip"],
                        "location": "flooded street",
                    }
                    for i in range(count)
                ],
            }
        ]
    }


def test_write_script_outlines_acts_then_writes_each_sequence(monkeypatch) -> None:
    calls = []

    async def fake(**kwargs):
        calls.append(kwargs)
        if kwargs["call_context"] == "studio feature outline":
            return (
                {
                    "acts": [
                        {
                            "title": t,
                            "summary": t,
                            "runtime_s": 600,
                            "sequences": [{"title": f"{t} {n}", "runtime_s": 300} for n in (1, 2)],
                        }
                        for t in ACTS
                    ]
                },
                "gemini",
                "g",
                "r",
            )
        if kwargs["agent_id"] == writing.HEAD_WRITER_AGENT_ID:
            return _script(300, 30), "gemini", "g", "r"
        return {"approved": True, "notes": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    result = asyncio.run(writing.write_script({"title": "Paper Boat", **FEATURE}))
    assert result.review.approved and result.outline_source == "model"
    assert [a["title"] for a in result.acts] == list(ACTS)
    assert [c["title"] for c in result.outline][:2] == ["Setup 1", "Setup 2"]
    assert [s.act for s in result.scenes] == [a for a in ACTS for _ in (1, 2)]
    assert result.scenes[-1].shots[0].id == "a3-q02-sc01-sh01"
    writer = [c["prompt"] for c in calls if c["call_context"] == "studio script writing"]
    assert len(writer) == 6 and "sequence 2 of 2 in act 3 of 3" in writer[-1]
    assert result.raw_scenes[0]["act"] == "Setup"
    total = sum(s.duration_s for scene in result.scenes for s in scene.shots)
    assert abs(total - 1800) <= 180


def test_write_script_feature_falls_back_to_three_acts(monkeypatch) -> None:
    async def fail(**_kwargs):
        raise RuntimeError("no model")

    monkeypatch.setattr(llm, "_call_with_agent_system", fail)
    result = asyncio.run(
        writing.write_script({"title": "Paper Boat", **FEATURE, "target_runtime_s": 1800})
    )
    assert result.outline_source == "fallback" and result.source == "fallback"
    assert [a["title"] for a in result.acts] == ["Act One", "Act Two", "Act Three"]
    assert {s.act for s in result.scenes} == {"Act One", "Act Two", "Act Three"}


# ---------------------------------------------------------------------------
# Acts of the cut and the trailer (pure)
# ---------------------------------------------------------------------------


def test_acts_for_cut_and_act_chapters() -> None:
    plan = _plan()
    cut = _cut(plan)
    acts = feature.acts_for_cut(plan, cut)
    assert [(a.number, a.title, a.start_s, a.duration_s) for a in acts] == [
        (1, "Setup", 0.0, 36.0),
        (2, "Storm", 36.0, 36.0),
        (3, "Home", 72.0, 36.0),
    ]
    assert acts[1].role == "act-2" and acts[1].to_dict()["timestamp"] == "0:36"
    assert [i.shot_id for i in feature.act_cut(cut, acts[1]).items] == [
        f"s{n}" for n in range(6, 12)
    ]
    chapters = episode.chapters_for_cut(plan, cut)
    inside = feature.act_chapters(chapters, acts[1])
    assert [(c.title, c.start_s) for c in inside] == [("Storm part 1", 0.0), ("Storm part 2", 18.0)]
    stray = edit.Cut(items=[_item("x", 2), *cut.items[:2]])
    assert feature.acts_for_cut(plan, stray)[0].title == "Act One"


def test_plan_trailer_holds_back_the_ending() -> None:
    plan = _plan({"s4": 9, "s7": 8})
    cut = _cut(plan)
    acts = feature.acts_for_cut(plan, cut)
    trailer = feature.plan_trailer(plan, cut, acts, max_s=40, min_s=10, shot_max_s=4)
    ids = [i.shot_id for i in trailer.cut.items]
    assert trailer.acts == (1, 2) and all(int(s[1:]) < 12 for s in ids)
    assert ids == sorted(ids, key=lambda s: int(s[1:]))  # story order
    assert "s4" in ids and "s7" in ids
    assert all(i.duration_s <= 4 for i in trailer.cut.items)
    assert trailer.cut.duration_s <= 40 and trailer.to_dict()["key"] == "trailer"
    assert feature.plan_trailer(plan, cut, acts, min_s=500) is None
    assert feature.plan_trailer(plan, edit.Cut(), acts) is None
    one = feature.plan_trailer(plan, cut, acts[:1], max_s=12, min_s=5)
    assert one.acts == (1,)  # a single act is not held back
    stills = edit.Cut(items=[_item(i.shot_id, i.duration_s, still=True) for i in cut.items])
    assert feature.plan_trailer(plan, stills, acts, min_s=1) is None


def test_screening_state() -> None:
    masters = [
        {
            "asset_id": "m1",
            "role": "act-1",
            "created_at": "2026-12-01",
            "metadata": {"act": {"title": "Setup"}},
        },
        {"asset_id": "m1b", "role": "act-1", "created_at": "2026-12-02", "metadata": {}},
        {"asset_id": "m2", "role": "act-2", "created_at": "2026-12-01", "metadata": {}},
        {"asset_id": "y", "role": "youtube", "created_at": "2026-12-01"},
        {"asset_id": "bad", "role": "act-x"},
        {"asset_id": "zero", "role": "act-0"},
    ]
    reviews = [
        {"act": 1, "master_asset_id": "m1", "decision": "approve"},
        {"act": 2, "master_asset_id": "m2", "decision": "changes", "notes": "slower", "at": "t"},
    ]
    state = feature.screening_state(masters, reviews)
    assert [(s["act"], s["master_asset_id"], s["decision"]) for s in state] == [
        (1, "m1b", "pending"),
        (2, "m2", "changes"),
    ]
    assert state[1]["notes"] == "slower"
    assert feature.unapproved_acts(state) == [1, 2]
    reviews.append({"act": 1, "master_asset_id": "m1b", "decision": "approve"})
    reviews.append({"act": 2, "master_asset_id": "m2", "decision": "approve"})
    assert feature.unapproved_acts(feature.screening_state(masters, reviews)) == []
    assert feature.act_number("act-3") == 3 and feature.act_number("trailer") is None


# ---------------------------------------------------------------------------
# Rendering act by act and screening against PostgreSQL
# ---------------------------------------------------------------------------


def _feature(storage) -> str:
    pid = sp.create_production(None, title="Paper Boat", brief=dict(FEATURE))["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=40)
    plan = _plan({"s1": 9, "s8": 9})
    for scene in plan:
        for shot in scene["shots"]:
            shot.pop("metadata")
    storage_shots.replace_shot_plan(None, pid, plan)
    sp.update_production(None, pid, status="in_production")
    for scene in plan:
        for shot in scene["shots"]:
            key = f"productions/{pid}/video/{shot['id']}.mp4"
            storage[key] = b"clip"
            storage_assets.record_asset(
                None,
                pid,
                kind="video",
                uri=f"s3://studio/{key}",
                role="clip",
                shot_plan_id=shot["id"],
                mime_type="video/mp4",
                provider="gemini",
                model="veo",
                duration_s=6,
            )
    return pid


class _ChapterStudio(_Studio):
    async def render(self, payload):
        result = await super().render(payload)
        result["measurements"]["chapters"] = list(payload["spec"].get("chapters") or [])
        return result


def test_feature_renders_each_act_and_a_trailer(db, storage) -> None:
    pid = _feature(storage)
    studio = _ChapterStudio()
    report = asyncio.run(render.run_render(None, pid, client=studio))
    assert report["status"] == "in_review", report
    assert [a["title"] for a in report["acts"]] == list(ACTS)
    assert all(a["master"]["passed"] for a in report["acts"])
    assert report["trailer"]["acts"] == [1, 2] and report["trailer"]["passed"]
    masters = {m["role"]: m for m in storage_assets.list_assets(None, pid, kind="master")}
    assert {"youtube", "tiktok", "act-1", "act-2", "act-3", "trailer"} <= set(masters)
    assert masters["act-2"]["metadata"]["act"]["title"] == "Storm"
    assert masters["act-2"]["width"] > masters["act-2"]["height"]
    assert len(masters["act-1"]["metadata"]["measurements"]["chapters"]) == 2
    assert all(int(s[1:]) < 12 for s in masters["trailer"]["metadata"]["trailer"]["shot_ids"])


def test_per_act_screenings_gate_the_film(client, db, storage) -> None:
    pid = _feature(storage)
    asyncio.run(render.run_render(None, pid, client=_ChapterStudio()))
    state = client.get(f"/internal/productions/{pid}/acts").json()
    assert [a["decision"] for a in state["acts"]] == ["pending"] * 3
    assert state["waiting_on"] == [1, 2, 3] and state["trailer"]["key"] == "trailer"
    early = client.post(f"/internal/productions/{pid}/review", json={"decision": "approve"})
    assert early.status_code == 409 and "waiting on act 1, 2, 3" in early.json()["detail"]
    for act in (1, 2):
        done = client.post(
            f"/internal/productions/{pid}/acts/{act}/review", json={"decision": "approve"}
        )
        assert done.status_code == 200 and done.json()["status"] == "in_review"
    assert (
        client.post(
            f"/internal/productions/{pid}/acts/9/review", json={"decision": "approve"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/internal/productions/{pid}/acts/0/review", json={"decision": "approve"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/internal/productions/{pid}/acts/3/review", json={"decision": "changes"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/internal/productions/{pid}/acts/3/review", json={"decision": "approve"}
        ).status_code
        == 200
    )
    approved = client.post(f"/internal/productions/{pid}/review", json={"decision": "approve"})
    assert approved.status_code == 200 and approved.json()["status"] == "delivered"
    assert (
        client.post(
            f"/internal/productions/{pid}/acts/1/review", json={"decision": "approve"}
        ).status_code
        == 409
    )
    assert client.get("/internal/productions/missing/acts").status_code == 404
    assert (
        client.post(
            "/internal/productions/missing/acts/1/review", json={"decision": "approve"}
        ).status_code
        == 404
    )


def test_notes_on_an_act_send_the_film_back(client, db, storage) -> None:
    pid = _feature(storage)
    asyncio.run(render.run_render(None, pid, client=_ChapterStudio()))
    sent = client.post(
        f"/internal/productions/{pid}/acts/2/review",
        json={"decision": "changes", "notes": "the storm needs more rain"},
    )
    assert sent.status_code == 200 and sent.json()["status"] == "in_production"
    assert sent.json()["acts"][1]["decision"] == "changes"
    # A fresh render makes new act masters, so every act is screened again.
    asyncio.run(render.run_render(None, pid, client=_ChapterStudio()))
    state = client.get(f"/internal/productions/{pid}/acts").json()
    assert state["waiting_on"] == [1, 2, 3]
