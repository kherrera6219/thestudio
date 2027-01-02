"""What a person changes by hand: the script, single shots and the storyboard, for free.

Sample mode with the real routes and PostgreSQL, as in ``test_idea_to_master``.
"""

from __future__ import annotations

import importlib
from typing import Any

import pytest
from test_idea_to_master import Studio, studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

sp = importlib.import_module("orchestrator.storage_productions")
intake = importlib.import_module("orchestrator.studio_intake")
board = importlib.import_module("orchestrator.studio.board")
sc = importlib.import_module("orchestrator.studio.script")
writing = importlib.import_module("orchestrator.studio_writing")
rules = importlib.import_module("orchestrator.studio.production_records")
cost = importlib.import_module("orchestrator.studio.cost")


def _shots(studio: Studio) -> list[dict[str, Any]]:
    return [shot for scene in studio.get()["scenes"] for shot in scene["shots"]]


def _cap(pid: str, cap: float) -> None:
    with sp.get_connection() as conn:
        conn.execute(
            "UPDATE productions SET cost_cap_usd = %s WHERE production_id = %s", (cap, pid)
        )


@pytest.fixture
def prices(studio, monkeypatch) -> None:
    """A written film with real prices in its estimate; nothing is bought in sample mode."""
    studio.write(cap=100)
    monkeypatch.setattr(intake, "studio_rates", lambda: cost.Rates(**intake.DEFAULT_STUDIO_RATES))
    studio.post("edit-shot", shot_id=studio.shot_ids()[0])


def test_a_rewrite_does_what_the_notes_say(studio):
    studio.write()
    before = _shots(studio)
    written = studio.post("script", notes="Make the ending funnier.")
    assert written["status"] == "ready"
    after = _shots(studio)
    assert [s["description"] for s in after[:-1]] == [s["description"] for s in before[:-1]]
    assert after[-1]["description"].endswith("Make the ending funnier.")
    assert studio.get()["metadata"]["script"]["client_notes"] == "Make the ending funnier."
    # Without notes it is a new script, and nothing of the old wish stays.
    studio.post("script")
    assert "client_notes" not in studio.get()["metadata"]["script"]


def test_the_writer_gets_the_notes_and_only_the_part_that_is_his():
    plan = [
        {
            "title": "One",
            "chapter": part,
            "shots": [{"description": f"{part} sails", "duration_s": 5}],
        }
        for part in ("Part 1", "Part 2")
    ]
    outline = [{"title": p["chapter"], "summary": "x", "runtime_s": 6} for p in plan]
    rewrite = writing.rewrite_of("Funnier", plan, {"outline": outline})
    assert [c.title for c in rewrite.outline] == ["Part 1", "Part 2"]
    told = "\n".join(rewrite.context("Part 2"))
    assert '"Funnier"' in told and "Part 2 sails" in told and "Part 1 sails" not in told
    assert writing.rewrite_of("", plan, {}).context() == []


def test_a_changed_shot_is_priced_and_keeps_the_other_pictures(studio, prices):
    first, second = _shots(studio)[:2]
    drawn = studio.post("storyboard/generate")
    assert drawn["remaining"] == 0 and drawn["generated"] == len(_shots(studio))
    price = studio.get()["cost_estimate_usd"]

    edited = studio.post(
        "edit-shot", shot_id=first["id"], description="The kite lands in a tree", duration_s=12
    )
    assert edited["status"] == "ready" and edited["cost_hold"] is None
    now = studio.get()
    assert now["cost_estimate_usd"] == edited["estimate"]["total_usd"] > price
    shot = _shots(studio)[0]
    assert (shot["description"], shot["duration_s"]) == ("The kite lands in a tree", 12)
    assert shot["metadata"]["revisions"][0]["before"]["description"] == first["description"]
    frames = {f["shot_id"]: f for f in now["metadata"]["script"]["storyboard"]}
    assert frames[first["id"]]["status"] == "planned"
    assert "The kite lands in a tree" in frames[first["id"]]["prompt"]
    assert frames[second["id"]]["status"] == "generated" and frames[second["id"]]["asset_id"]

    # Only the changed one is drawn, and one that is there only when asked for.
    assert studio.post("storyboard/generate")["generated"] == 1
    old = frames[second["id"]]["asset_id"]
    studio.post("storyboard/generate", 400, redraw=True)
    studio.post("storyboard/generate", 404, shot_ids=["nope"])
    again = studio.post("storyboard/generate", shot_ids=[second["id"]], redraw=True)
    assert again["generated"] == 1
    frames = {f["shot_id"]: f for f in again["storyboard"]}
    assert frames[second["id"]]["asset_id"] != old


def test_an_edit_over_the_cap_waits_for_a_person(studio, prices):
    _cap(studio.pid, studio.get()["cost_estimate_usd"])
    shot = _shots(studio)[0]
    edited = studio.post("edit-shot", shot_id=shot["id"], duration_s=15)
    assert edited["status"] == "needs_approval" and edited["cost_hold"]
    studio.post("produce", 409)
    shorter = studio.post("edit-shot", shot_id=shot["id"], duration_s=shot["duration_s"])
    assert shorter["status"] == "ready" and "cost_hold" not in studio.get()["metadata"]


def test_legal_reads_every_new_word(studio):
    studio.write()
    shot = _shots(studio)[0]
    refused = studio.post("edit-shot", 409, shot_id=shot["id"], dialogue="Hi, Famous Person")
    assert "Famous Person" in str(refused)
    assert _shots(studio)[0]["dialogue"] == shot["dialogue"]
    studio.post("edit-shot", 404, shot_id="nope", camera="Still")


def test_a_plan_from_outside_needs_the_same_once_the_brief_is_locked(studio, prices):
    path = f"/internal/productions/{studio.pid}/shot-plan"

    def put(description: str, seconds: float = 6) -> Any:
        shots = [{"id": f"n{n}", "description": description, "duration_s": seconds} for n in (1, 2)]
        return studio.api.put(path, json={"scenes": [{"id": "a", "title": "A", "shots": shots}]})

    assert put("Famous Person waves").status_code == 409
    assert len(_shots(studio)) == 3
    stored = put("Pip waves")
    assert stored.status_code == 200 and stored.json()["shot_count"] == 2, stored.text
    now = studio.get()["metadata"]["script"]
    assert now["source"] == "client" and [f["shot_id"] for f in now["storyboard"]] == ["n1", "n2"]
    _cap(studio.pid, 0.01)
    assert put("Pip waves again").json()["cost_hold"]


SHOT = {"description": "Pip sails", "dialogue": "", "narration": "Slowly now", "duration_s": 5}


@pytest.mark.parametrize(
    ("fields", "words"),
    [
        ({"description": "  "}, "needs a description"),
        ({"duration_s": 8}, "10 to 15 seconds"),
        ({"duration_s": 16}, "10 to 15 seconds"),
        ({"dialogue": "word " * 40}, "Shorten it"),
    ],
)
def test_an_edit_that_cannot_be_filmed_is_refused(fields, words):
    with pytest.raises(rules.ProductionError, match=words):
        board.checked_edit(SHOT, fields)


def test_only_real_changes_count():
    # An older shot of 5 seconds keeps its length when something else changes.
    assert board.checked_edit(SHOT, {"description": "Pip sails", "duration_s": 5}) == {}
    assert board.checked_edit(SHOT, {"narration": ""}) == {"narration": ""}
    assert board.new_words({"narration": "", "camera": "Wide", "duration_s": 4}) == "Wide"
