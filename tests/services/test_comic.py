"""The film as a comic before the filming: planning, drawing and what reaches the clip."""

from __future__ import annotations

import importlib
from typing import Any

import pytest
from test_idea_to_master import Studio, studio  # noqa: F401
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_render import storage  # noqa: F401

board = importlib.import_module("orchestrator.studio.board")
brief_rules = importlib.import_module("orchestrator.studio.brief")
comic = importlib.import_module("orchestrator.studio.comic")
cost = importlib.import_module("orchestrator.studio.cost")
generation = importlib.import_module("orchestrator.routes.productions.generation")
intake = importlib.import_module("orchestrator.studio_intake")
narration = importlib.import_module("orchestrator.studio.narration")
qc = importlib.import_module("orchestrator.studio.qc")
rules = importlib.import_module("orchestrator.studio.production_records")
shoot = importlib.import_module("orchestrator.studio.shoot")

BRIEF = brief_rules.normalize_brief(
    {
        "title": "The Catch",
        "logline": "A cat catches a ball",
        "visual_style": "animation",
        "characters": [{"name": "Tux", "description": "a tuxedo cat, number 88"}],
        "locations": ["stadium"],
    }
)[0]
PANELS = ["Tux looks up left", "The ball flies in from the left", "Tux catches it"]
SHOT = {
    "id": "s1",
    "description": "Tux catches the ball",
    "duration_s": 5,
    "characters": ["Tux"],
    "location": "stadium",
    "dialogue": "Mine!",
    "metadata": {
        "panels": PANELS,
        "voice_notes": "Tux: out of breath",
        "sound_notes": "A thud",
        "setting_notes": "Wet grass",
        "setting_matters": True,
        "clip_notes": "No logos",
    },
}


def _shots(studio: Studio) -> list[dict[str, Any]]:
    return [shot for scene in studio.get()["scenes"] for shot in scene["shots"]]


def _frames(studio: Studio) -> dict[str, dict[str, Any]]:
    found = studio.get()["metadata"]["script"]["storyboard"]
    return {f["shot_id"]: f for f in found}


def _pages(studio: Studio, shot_id: str) -> list[str]:
    return [page.get("asset_id") for page in _frames(studio)[shot_id]["comic"]["pages"]]


@pytest.mark.parametrize(
    ("seconds", "panels", "pages"), [(2, 3, 1), (5, 3, 1), (8, 5, 2), (10, 7, 2), (15, 10, 3)]
)
def test_a_longer_scene_has_more_panels(seconds, panels, pages):
    assert cost.usual_panels(seconds) == panels
    assert cost.comic_pages(panels) == pages
    drawn = comic.pages_of([str(n) for n in range(panels)])
    assert len(drawn) == pages and [n for page in drawn for n in page] == [
        str(n) for n in range(panels)
    ]
    assert max(map(len, drawn)) - min(map(len, drawn)) <= 1


def test_the_estimate_pays_for_every_page():
    shot = importlib.import_module("orchestrator.studio.shots")
    scenes = [shot.Scene("a", "A", [shot.Shot("s", "a", "x", 15), shot.Shot("t", "a", "x", 3)])]
    lines = cost.estimate_production_cost(scenes, cost.Rates(image_per_item=1)).lines
    assert lines["storyboard"] == 4


@pytest.mark.parametrize(
    ("count", "upright", "wide"),
    [(1, "9:16", "16:9"), (2, "1:1", "1:1"), (3, "16:9", "9:16"), (4, "9:16", "16:9")],
)
def test_a_page_leaves_each_panel_the_films_shape(count, upright, wide):
    panels = ["x"] * count
    assert (comic.page_aspect(panels, "9:16"), comic.page_aspect(panels, "16:9")) == (upright, wide)


def test_an_answer_without_usable_panels_is_left_out():
    def item(sid: str, panels: Any) -> dict[str, Any]:
        return {"id": sid, "panels": panels, "sound": "Wind", "setting_matters": "yes"}

    raw = {
        "shots": [
            item("a", PANELS),
            item("b", PANELS[:2]),
            item("c", "x"),
            item("d", [*PANELS, " "]),
            item("e", ["x"] * 13),
            item("stranger", PANELS),
            "x",
        ]
    }
    found = comic.parse_answer(raw, ["a", "b", "c", "d", "e"])
    assert [*found] == ["a"]
    assert found["a"]["sound_notes"] == "Wind" and found["a"]["setting_matters"] is False
    assert comic.parse_answer(None, ["a"]) == comic.parse_answer({"shots": 1}, ["a"]) == {}


def test_what_a_person_wrote_is_not_planned_over():
    planned = {"panels": PANELS, "sound_notes": "x", "music_notes": "y", "setting_matters": False}
    assert comic.without_kept(planned, SHOT) == {"panels": PANELS, "music_notes": "y"}


def test_the_artist_sees_the_shots_around_and_how_they_join():
    after = {"id": "s2", "description": "Tux runs", "metadata": {"flow": {"opens": "From left"}}}
    told = comic.build_prompt(BRIEF, [SHOT, after], ["s2"])
    assert '"shot_before": "Tux catches it"' in told and '"must_opens": "From left"' in told
    assert '"id": "s1"' not in told


def test_the_clip_is_ordered_and_judged_by_the_panels():
    order = shoot.shot_prompt(SHOT, BRIEF)
    first, then, last = (order.index(text) for text in PANELS)
    assert first < then < last
    for words in (
        "How the voices sound here: Tux: out of breath",
        "Heard: A thud",
        "Wet grass; it stays in view",
        "The client asks: No logos",
    ):
        assert words in order
    review = qc.build_review_prompt(BRIEF, SHOT, frames=[], references=[])
    assert PANELS[1] in review and "They matter in this shot" in review and "No logos" in review
    casual = {**SHOT, "metadata": {**SHOT["metadata"], "setting_matters": False}}
    assert "They hardly matter" in "\n".join(comic.review_lines(casual))
    assert comic.film_lines({"id": "s"}) == comic.review_lines({"id": "s"}) == []


def test_many_long_panels_leave_room_for_the_look():
    shot = {**SHOT, "metadata": {"panels": ["word " * 59 + "end"] * 12}}
    assert len(comic.film_lines(shot)[0]) < 2100
    assert "Look: animation style" in shoot.shot_prompt(shot, BRIEF)


def test_a_voice_note_reaches_the_narrator_unless_somebody_else_speaks():
    shot = {"id": "s", "narration": "Once", "metadata": {"voice_notes": "Whispered"}}
    [job] = narration.narration_jobs([{"shots": [shot]}], BRIEF)
    assert job.delivery.endswith("In this line: Whispered")
    [job] = narration.narration_jobs([{"shots": [{**shot, "dialogue": "Hi"}]}], BRIEF)
    assert "Whispered" not in job.delivery


def test_panels_are_taken_out_replanned_or_refused():
    four = [*PANELS, "He lands"]
    assert board.checked_edit(SHOT, {"panels": [*four, ""]}) == {"panels": four}
    assert board.checked_edit(SHOT, {"panels": ["", " "]}) == {"panels": []}
    assert board.checked_edit(SHOT, {"panels": PANELS, "sound_notes": "A thud"}) == {}
    assert board.checked_edit(SHOT, {"setting_matters": False}) == {"setting_matters": False}
    with pytest.raises(rules.ProductionError, match="3 to 12 panels"):
        board.checked_edit(SHOT, {"panels": PANELS[:2]})
    assert board.new_words({"panels": PANELS, "voice_notes": "Loud"}).splitlines() == [
        "Loud",
        *PANELS,
    ]


def test_the_comic_is_planned_drawn_and_changed(studio):
    studio.write()
    count = len(_shots(studio))
    drawn = studio.post("storyboard/generate", comic=True)
    assert (drawn["generated"], drawn["remaining"], drawn["failed"]) == (2 * count, 0, [])
    first, second = _shots(studio)[:2]
    assert len(first["metadata"]["panels"]) == 7
    assert first["metadata"]["sound_notes"] == "Water and a light wind"
    assert first["metadata"]["setting_matters"] is True
    assert studio.post("storyboard/generate", comic=True)["generated"] == 0

    # New words on one panel: only this shot is drawn again, and its other notes stay.
    old, other = _pages(studio, first["id"]), _pages(studio, second["id"])
    panels = ["Pip looks left", *first["metadata"]["panels"][1:]]
    studio.post("edit-shot", shot_id=first["id"], panels=panels, clip_notes="Slowly")
    assert _pages(studio, first["id"]) == old
    assert studio.post("storyboard/generate", comic=True)["generated"] == 1
    assert _pages(studio, first["id"]) != old and _pages(studio, second["id"]) == other
    shot = _shots(studio)[0]["metadata"]
    assert shot["panels"] == panels and shot["clip_notes"] == "Slowly"

    # A new description needs new panels; the person's note is not lost.
    studio.post("edit-shot", shot_id=first["id"], description="Pip swims away")
    assert _shots(studio)[0]["metadata"]["panels"] == []
    assert "comic" not in _frames(studio)[first["id"]]
    assert studio.post("storyboard/generate", comic=True)["generated"] == 2
    shot = _shots(studio)[0]["metadata"]
    assert shot["panels"][0] == "It starts: Pip swims away" and shot["clip_notes"] == "Slowly"


def test_a_longer_plan_draws_only_the_pages_that_changed(studio):
    studio.write()
    sid = _shots(studio)[0]["id"]
    studio.post("edit-shot", shot_id=sid, panels=[f"Step {n}" for n in range(10)])
    assert studio.post("storyboard/generate", comic=True, shot_ids=[sid])["generated"] == 3
    before = _pages(studio, sid)
    panels = [f"Step {n}" for n in range(9)] + ["The end"]
    studio.post("edit-shot", shot_id=sid, panels=panels)
    assert studio.post("storyboard/generate", comic=True, shot_ids=[sid])["generated"] == 1
    after = _pages(studio, sid)
    assert after[:2] == before[:2] and after[2] != before[2]
    again = studio.post("storyboard/generate", comic=True, shot_ids=[sid], redraw=True)
    assert again["generated"] == 3 and not set(_pages(studio, sid)) & {*before, *after}


def test_a_shot_without_an_answer_says_so_and_the_rest_is_drawn(studio, monkeypatch):
    studio.write()
    real = comic.parse_answer
    lost = _shots(studio)[0]["id"]

    def without_first(raw, wanted):
        return {k: v for k, v in real(raw, wanted).items() if k != lost}

    monkeypatch.setattr(comic, "parse_answer", without_first)
    drawn = studio.post("storyboard/generate", comic=True)
    assert drawn["failed"] == [{"shot_id": lost, "status": 422}] and drawn["remaining"] == 1
    assert _frames(studio)[lost]["comic"]["error"] == generation.NO_PANELS
    monkeypatch.setattr(comic, "parse_answer", real)
    assert studio.post("storyboard/generate", comic=True)["remaining"] == 0
    assert "error" not in _frames(studio)[lost]["comic"]


def test_legal_reads_the_notes_before_they_are_kept(studio):
    studio.write()
    sid = _shots(studio)[0]["id"]
    studio.post("storyboard/generate", comic=True)
    before = _pages(studio, sid)
    refused = studio.post("edit-shot", 409, shot_id=sid, sound_notes="Famous Person sings")
    assert "Famous Person" in str(refused)
    assert _pages(studio, sid) == before
