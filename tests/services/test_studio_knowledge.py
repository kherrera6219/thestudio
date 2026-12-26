"""The film playbooks, the knowledge lake that serves them, and the production status sheet."""

from __future__ import annotations

import asyncio
import dataclasses
import importlib
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

activity = importlib.import_module("orchestrator.studio.activity")
brief_rules = importlib.import_module("orchestrator.studio.brief")
guidance = importlib.import_module("orchestrator.studio.project_guidance")
llm = importlib.import_module("orchestrator.llm_delegation")
llm_safety = importlib.import_module("orchestrator.llm_safety")
playbooks = importlib.import_module("orchestrator.studio.playbooks")
rights = importlib.import_module("orchestrator.studio.rights")
roster = importlib.import_module("orchestrator.studio.roster")
runtime = importlib.import_module("orchestrator.runtime")
sheets = importlib.import_module("orchestrator.studio.status_sheet")
sk = importlib.import_module("orchestrator.storage_knowledge")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
studio_context = importlib.import_module("orchestrator.studio_context")
studio_intake = importlib.import_module("orchestrator.studio_intake")

from test_studio_productions import (  # noqa: F401
    GOOD_BRIEF,
    _make,
    _plan,
    client,
    db,
    pg_dsn,
)

PACK = playbooks.film_pack()
GUIDES = [p for p in PACK.playbooks if p.kind == "guide"]
PROJECT_TYPES = ("narrative", "explainer", "faceless_channel", "ad", "music_video")
WRITER = "STUDIO-03-HEAD-WRITER"
QC = "STUDIO-23-CREATIVE-QC"
LEGAL = "STUDIO-30-LEGAL"
EMPTY = {"scenes": 0, "shots": [], "references": [], "assets": {}}


# ---------------------------------------------------------------------------
# The pack
# ---------------------------------------------------------------------------


def test_the_manifest_and_the_files_agree() -> None:
    manifest = json.loads((playbooks.PACK_DIR / "manifest.json").read_text(encoding="utf-8"))
    listed = [entry["file"] for entry in manifest["entries"]]
    on_disk = {
        p.relative_to(playbooks.PACK_DIR).as_posix()
        for folder in ("core", "guides")
        for p in (playbooks.PACK_DIR / folder).glob("*.md")
    }
    assert set(listed) == on_disk and len(listed) == len(on_disk)
    ids = [p.doc_id for p in PACK.playbooks]
    assert len(ids) == len(set(ids))
    assert manifest["reviewed"] < manifest["review_due"]


@pytest.mark.parametrize("book", PACK.playbooks, ids=lambda b: b.doc_id)
def test_a_playbook_is_complete_and_its_scopes_exist(book) -> None:
    assert book.title and book.summary and book.body
    assert set(book.roles) <= playbooks.READERS
    assert set(book.content_types) <= set(brief_rules.CONTENT_TYPES)
    assert set(book.visual_styles) <= set(brief_rules.VISUAL_STYLES)
    assert set(book.tiers) <= set(brief_rules.PRODUCTION_TIERS)
    # Sources stay in the file for people; agents get the advice only.
    assert "http" not in book.body and "Sources" not in book.body
    if book.kind == "guide":
        assert book.keywords
        assert len(book.body) <= playbooks.MAX_GUIDE_CHARS


def test_every_file_names_its_sources() -> None:
    for path in playbooks.PACK_DIR.glob("*/*.md"):
        assert playbooks.sections(path.read_text(encoding="utf-8"))["Sources"], path.name


def test_the_pack_passes_the_outbound_safety_check() -> None:
    for book in PACK.playbooks:
        assert not llm_safety.check_outbound_prompt(book.body, "test"), book.doc_id


def test_each_project_type_has_one_core_playbook_with_known_sections() -> None:
    cores = [p for p in PACK.playbooks if p.kind == "core"]
    assert sorted(t for p in cores for t in p.content_types) == sorted(PROJECT_TYPES)
    for core in cores:
        assert set(playbooks.sections(core.body)) - {""} == set(playbooks.CORE_SECTIONS)


# ---------------------------------------------------------------------------
# Core playbooks reach the agents without the lake
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("content_type", PROJECT_TYPES)
def test_the_core_playbook_is_in_a_roles_guidance(content_type: str) -> None:
    for role in playbooks.READERS - {"DP"}:
        text = "\n".join(guidance.guidance(role, content_type))
        assert "Studio playbook" in text and "What good looks like:" in text, role
    assert "Questions for the brief:" in "\n".join(guidance.guidance("PRODUCER", content_type))
    assert "Questions for the brief:" not in "\n".join(guidance.guidance("DIRECTOR", content_type))
    assert "Studio playbook" not in "\n".join(guidance.guidance("LEGAL", content_type))


def test_an_unknown_project_type_has_no_core_playbook() -> None:
    assert playbooks.core_lines("HEAD_WRITER", "other") == []
    assert playbooks.core_lines("HEAD_WRITER", "") == []


def test_pick_takes_whole_guides_that_fit() -> None:
    size = playbooks.MAX_GUIDE_CHARS
    found = [
        {"doc_id": "a", "title": "A", "body": "x" * (size - 100)},
        {"doc_id": "b", "title": "B", "body": "x" * 200},
        {"doc_id": "c", "title": "C", "body": "## Do\n\nthis"},
    ]
    picked = playbooks.pick(found)
    assert [g["doc_id"] for g in picked] == ["a", "c"]
    assert "Do:" in playbooks.guide_lines(picked) and playbooks.guide_lines([]) == []


# ---------------------------------------------------------------------------
# The lake
# ---------------------------------------------------------------------------


def test_publish_is_idempotent_and_can_go_back(db) -> None:
    assert sk.active_revision(None, "film") is None
    assert sk.publish(None, PACK) is True
    assert sk.publish(None, PACK) is False
    newer = dataclasses.replace(PACK, version="9.0.0", digest="f" * 64)
    assert sk.publish(None, newer) is True
    assert sk.active_revision(None, "film") == newer.revision_id
    assert sk.publish(None, PACK) is True
    assert sk.active_revision(None, "film") == PACK.revision_id
    with db() as conn:
        rows = conn.execute("SELECT COUNT(*) FROM knowledge_documents").fetchone()
    assert rows[0] == 2 * len(PACK.playbooks)


def _titles(role: str, needs: str, **scope: str) -> list[str]:
    return [g["doc_id"] for g in sk.search(None, "film", role=role, needs=needs, **scope)]


def test_search_respects_scope_and_ranks_the_job_first(db) -> None:
    sk.publish(None, PACK)
    by_id = {p.doc_id: p for p in PACK.playbooks}
    refused = _titles("DP", "prompt rewrite", content_type="narrative", visual_style="photoreal")
    assert refused[0] == "G-25"
    for role in playbooks.READERS:
        for style in brief_rules.VISUAL_STYLES:
            for doc_id in _titles(
                role, "shot review style", content_type="ad", visual_style=style, tier="short"
            ):
                book = by_id[doc_id]
                assert book.kind == "guide"
                assert not book.roles or role in book.roles
                assert not book.content_types or "ad" in book.content_types
                assert not book.visual_styles or style in book.visual_styles
                assert not book.tiers or "short" in book.tiers
    assert _titles("HEAD_WRITER", "") == []
    assert _titles("HEAD_WRITER", "' ; -- & | ! :*") == []


def test_every_guide_can_be_found(db) -> None:
    """A guide that no role could ever be given is dead weight."""
    sk.publish(None, PACK)
    for guide in GUIDES:
        found = [
            _titles(
                role,
                f"{guide.title} {guide.keywords}",
                content_type=(guide.content_types or ("narrative",))[0],
                visual_style=(guide.visual_styles or ("photoreal",))[0],
                tier=(guide.tiers or ("short",))[0],
            )[: playbooks.MAX_GUIDES]
            for role in guide.roles or ("DIRECTOR",)
        ]
        assert any(guide.doc_id in ids for ids in found), guide.doc_id


def test_startup_publishes_and_survives_a_broken_lake(db, monkeypatch) -> None:
    runtime._publish_playbooks(None)
    assert sk.active_revision(None, "film") == PACK.revision_id

    def _broken(*_args):
        raise RuntimeError("no table")

    monkeypatch.setattr(runtime.storage_knowledge, "publish", _broken)
    runtime._publish_playbooks(None)


# ---------------------------------------------------------------------------
# The status sheet
# ---------------------------------------------------------------------------


def _production(status: str, **metadata) -> dict:
    production = {
        "title": "Paper Boat",
        "status": status,
        "tier": "short",
        "brief": dict(GOOD_BRIEF),
        "brief_locked_at": None if status == "draft" else "2026-12-23T00:00:00Z",
        "cost_cap_usd": 40.0,
        "cost_actual_usd": 0.0,
        "metadata": metadata,
    }
    if status != "draft":
        digest = rights.text_digest({"title": "Paper Boat", **GOOD_BRIEF})
        production["metadata"] = {
            "direction": {
                "brief_digest": digest,
                "plan": {"vision": "A small boat, a big night."},
                "style_guide": {"palette": "teal and amber"},
            },
            "script": {"status": "ready", "drafts": 2, "brief_digest": digest},
            **metadata,
        }
    return production


def _notes(sheet: dict) -> list[str]:
    return [f"{n['by']}: {n['note']}" for n in sheet["open"]]


def test_a_draft_shows_only_a_rights_review_of_this_brief() -> None:
    flags = [{"name": "Acme", "reason": "a brand"}]
    current = {"digest": rights.text_digest(GOOD_BRIEF), "flags": flags}
    sheet = sheets.build_sheet(_production("draft", rights_review=current), EMPTY)
    assert _notes(sheet) == ["Legal: flagged Acme: a brand"]
    assert sheet["decided"] == [] and sheet["done"] == []
    stale = {**current, "digest": "older"}
    assert sheets.build_sheet(_production("draft", rights_review=stale), EMPTY)["open"] == []


def test_work_for_an_earlier_brief_is_not_reported_as_done() -> None:
    production = _production("brief_locked")
    ready = sheets.build_sheet(production, EMPTY)
    assert any("Director's vision: A small boat" in line for line in ready["decided"])
    assert any("script approved after 2 drafts" in line for line in ready["done"])
    assert ready["next"] == ["Make the references, then film the shots"]

    # The brief was re-opened, edited and locked again; the plan is remade before the script.
    production["brief"]["logline"] = "Something else."
    changed = sheets.build_sheet(production, EMPTY)
    assert not any("vision" in line for line in changed["decided"]) and changed["done"] == []
    digest = rights.text_digest({"title": "Paper Boat", **production["brief"]})
    production["metadata"]["direction"]["brief_digest"] = digest
    replanned = sheets.build_sheet(production, EMPTY)
    assert any("vision" in line for line in replanned["decided"]) and replanned["done"] == []
    assert replanned["next"] == ["Write the script"]


def test_an_approved_estimate_moves_the_sheet_on() -> None:
    digest = rights.text_digest({"title": "Paper Boat", **GOOD_BRIEF})
    script = {"status": "needs_approval", "drafts": 1, "brief_digest": digest}
    held = _production("brief_locked", script=script, cost_hold={"estimate_usd": 60})
    sheet = sheets.build_sheet(held, EMPTY)
    assert "$60.00 estimate is over the spend cap" in _notes(sheet)[0]
    assert sheet["next"] == ["The client approves the estimate or shortens the script"]
    cleared = _production("brief_locked", script=script, estimate_approval={"estimate_usd": 60})
    sheet = sheets.build_sheet(cleared, EMPTY)
    assert "Client approved the shot-list estimate of $60.00" in sheet["decided"]
    assert sheet["next"] == ["Make the references, then film the shots"] and sheet["open"] == []


def test_a_production_in_progress() -> None:
    production = _production(
        "in_production",
        reviews=[{"decision": "changes", "notes": "Warmer ending"}],
        act_reviews=[
            {"act": 1, "decision": "changes", "notes": "old"},
            {"act": 1, "decision": "approve", "notes": ""},
        ],
    )
    production["cost_actual_usd"] = 12.5
    progress = {
        "scenes": 1,
        "shots": [
            {"id": "s1", "status": "generated", "duration_s": 4, "qc": {"verdict": "pass"}},
            {
                "id": "s2",
                "status": "generated",
                "duration_s": 4,
                "qc": {"verdict": "redo", "issues": ["two hats"]},
            },
            {"id": "s3", "status": "planned", "duration_s": 4, "qc": {}},
        ],
        "references": [
            {"subject": "character:pip", "verdict": "pass"},
            {"subject": "location:quay", "verdict": "reject", "issues": ["a logo"]},
        ],
        "assets": {"narration": 1, "sfx": 2, "music": 1},
    }
    sheet = sheets.build_sheet(production, progress)
    assert "Art department: references ready for character pip" in sheet["done"]
    assert "Camera: 2 of 3 shots filmed; Creative QC passed 1" in sheet["done"]
    assert "Voice: 1 narration line recorded" in sheet["done"]
    assert "Sound: 2 effects made" in sheet["done"]
    assert "Spent so far: $12.50 of $40.00" in sheet["done"]
    assert _notes(sheet) == [
        "Client: Warmer ending",
        "Art Reviewer: rejected the reference for location quay: a logo",
        "Creative QC: shot s2: two hats",
    ]
    assert sheet["next"] == ["Film 1 more shot, then review, sound and the edit"]
    # A reviewer judges new work without its own earlier verdicts; everyone else sees them.
    assert "two hats" in "\n".join(sheets.sheet_lines(sheet, "DIRECTOR"))
    assert "two hats" not in "\n".join(sheets.sheet_lines(sheet, "CREATIVE_QC"))
    assert "a logo" not in "\n".join(sheets.sheet_lines(sheet, "ART_REVIEWER"))


def test_the_sheet_stays_short() -> None:
    shots = [
        {
            "id": f"s{n}",
            "status": "generated",
            "duration_s": 4,
            "qc": {"verdict": "redo", "issues": ["wrong " * 200]},
        }
        for n in range(400)
    ]
    sheet = sheets.build_sheet(_production("in_production"), {**EMPTY, "shots": shots})
    assert len(sheet["open"]) == sheets.MAX_NOTES
    lines = sheets.sheet_lines(sheet, "DIRECTOR")
    assert f"- and {sheets.MAX_NOTES - sheets.MAX_PROMPT_NOTES} more" in lines
    assert len("\n".join(lines)) < 4000


def test_in_review_and_after() -> None:
    final = {"mix": {"notes": ["music too loud"]}, "director": {"notes": ["trim the end"]}}
    sheet = sheets.build_sheet(_production("in_review", final_review=final), EMPTY)
    assert _notes(sheet) == ["Mix Reviewer: music too loud", "Director: trim the end"]
    done = sheets.build_sheet(_production("delivered", final_review=final), EMPTY)
    assert done["open"] == [] and done["next"] == ["Nothing"]


def test_progress_is_read_from_the_records(db) -> None:
    pid = _make(db)["production_id"]
    storage_shots.replace_shot_plan(None, pid, _plan())
    assert storage_shots.production_progress(None, pid)["shots"][0] == {
        "id": "s1",
        "status": "planned",
        "duration_s": 30.0,
        "qc": {},
    }

    def clip(shot: str) -> str:
        return storage_assets.record_asset(
            None, pid, kind="video", uri="s3://b/c.mp4", shot_plan_id=shot
        )["asset_id"]

    def judge(shot: str, asset: str) -> None:
        qc = {"verdict": "redo", "issues": ["two hats"], "asset_id": asset}
        with db() as conn:
            now = conn.execute("SELECT clock_timestamp()").fetchone()[0].isoformat()
        storage_shots.merge_shot_metadata(None, pid, shot, {"qc": {**qc, "at": now}})

    judge("s1", clip("s1"))
    judge("s2", clip("s2"))
    clip("s2")  # filmed again after the review
    for subject, verdict in (("character:pip", "replaced"), ("character:pip", "pass")):
        storage_assets.record_asset(
            None,
            pid,
            kind="image",
            role="character_ref",
            uri="s3://b/p.png",
            metadata={"subject": subject, "art_review": {"verdict": verdict}},
        )
    progress = storage_shots.production_progress(None, pid)
    assert [bool(s["qc"]) for s in progress["shots"]] == [True, False, False]
    assert progress["references"] == [{"subject": "character:pip", "verdict": "pass"}]
    assert progress["scenes"] == 2 and progress["assets"]["clip"] == 2


def test_status_sheet_route(db, client) -> None:
    pid = _make(db)["production_id"]
    body = client.get(f"/internal/productions/{pid}/status-sheet").json()
    assert body["production_id"] == pid and body["title"] == "Paper Boat"
    assert body["stage"] == "The brief is being written" and body["open"] == []
    assert client.get("/internal/productions/nope/status-sheet").status_code == 404


# ---------------------------------------------------------------------------
# What an agent is sent
# ---------------------------------------------------------------------------


def _sent(monkeypatch, agent_id: str, call_context: str, production_id: str = "") -> str:
    sent = []

    async def _model(**kwargs):
        sent.append(kwargs["prompt"])
        return {}, "gemini", "test", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", _model)

    async def _run() -> None:
        with activity.for_production(production_id):
            await studio_intake._call_json(agent_id, "Return only JSON.", call_context)

    asyncio.run(_run())
    return sent[0]


def test_an_agent_reads_the_sheet_and_the_guides_before_its_task(db, monkeypatch) -> None:
    sk.publish(None, PACK)
    pid = _make(db)["production_id"]
    prompt = _sent(monkeypatch, WRITER, "studio head writer", pid)
    assert prompt.startswith("PRODUCTION STATUS SHEET")
    assert "Paper Boat. Stage: The brief is being written." in prompt
    assert 1 <= len(re.findall(r"^How-to guide: ", prompt, re.MULTILINE)) <= playbooks.MAX_GUIDES
    assert prompt.endswith("YOUR TASK:\nReturn only JSON.")
    assert not llm_safety.check_outbound_prompt(prompt, "test")


def test_legal_and_work_outside_a_production_get_the_task_alone(db, monkeypatch) -> None:
    sk.publish(None, PACK)
    pid = _make(db)["production_id"]
    assert _sent(monkeypatch, LEGAL, "studio rights review", pid) == "Return only JSON."
    assert _sent(monkeypatch, WRITER, "studio head writer") == "Return only JSON."
    with activity.for_production("gone"):
        alone = studio_context.with_context(WRITER, "Return only JSON.", "studio head writer")
        assert asyncio.run(alone) == "Return only JSON."


def test_a_failure_never_stops_the_work(db, monkeypatch) -> None:
    pid = _make(db)["production_id"]

    def _broken(*_args, **_kwargs):
        raise RuntimeError("down")

    with monkeypatch.context() as patch:
        patch.setattr(sk, "search", _broken)
        prompt = _sent(patch, WRITER, "studio head writer", pid)
        assert prompt.startswith("PRODUCTION STATUS SHEET") and "How-to guide" not in prompt
    monkeypatch.setattr(storage_shots, "production_progress", _broken)
    assert _sent(monkeypatch, WRITER, "studio head writer", pid) == "Return only JSON."


@pytest.mark.parametrize("agent", roster.STUDIO_ROSTER, ids=lambda a: a.short_code)
def test_only_roles_that_use_a_model_read_playbooks(agent) -> None:
    uses_model = roster.runs_as(agent.agent_id) == "model"
    assert (agent.short_code in playbooks.READERS) == (uses_model and agent.short_code != "LEGAL")
