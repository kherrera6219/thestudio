"""The Flow Master: how shots are planned to join, and what is done about a cut that does not."""

from __future__ import annotations

import asyncio
import importlib

import pytest
from test_studio_dailies import _film, _Talking
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_shoot import BRIEF, _locked, _Provider, _registry, storage  # noqa: F401

flow = importlib.import_module("orchestrator.studio.flow")
edit = importlib.import_module("orchestrator.studio.edit")
shots = importlib.import_module("orchestrator.studio.shots")
shoot = importlib.import_module("orchestrator.studio.shoot")
retakes = importlib.import_module("orchestrator.studio.retakes")
records = importlib.import_module("orchestrator.studio.production_records")
brief_mod = importlib.import_module("orchestrator.studio.brief")
sp = importlib.import_module("orchestrator.storage_productions")
storage_shots = importlib.import_module("orchestrator.storage_shots")
studio_dailies = importlib.import_module("orchestrator.studio_dailies")
studio_flow = importlib.import_module("orchestrator.studio_flow")
studio_intake = importlib.import_module("orchestrator.studio_intake")
studio_qc = importlib.import_module("orchestrator.studio_qc")
studio_render = importlib.import_module("orchestrator.studio_render")
llm = importlib.import_module("orchestrator.llm_delegation")

BALL = "The ball is already in front of the receiver."


def _brief():
    return brief_mod.normalize_brief({"title": "Paper Boat", **BRIEF})[0]


def _item(sid: str, seconds: float = 10.0, **over):
    values = {
        "shot_id": sid,
        "asset_id": f"a-{sid}",
        "uri": f"s3://b/{sid}.mp4",
        "duration_s": seconds,
        **over,
    }
    return edit.CutItem(**values)


def _plan(*ids: str, **joins: str):
    return [
        {
            "shots": [
                {"id": sid, "status": "generated", "metadata": {"flow": {"join": joins.get(sid)}}}
                for sid in ids
            ]
        }
    ]


def _row(number: int, verdict: str, **over):
    return {"cut": number, "verdict": verdict, "why": BALL, **over}


# ---------------------------------------------------------------------------
# Before the filming
# ---------------------------------------------------------------------------


def test_the_plan_follows_what_moves_over_the_cut() -> None:
    scene = shots.Scene("a", "Field", [shots.Shot("s1", "a", "He throws the ball", 10)])
    asked = flow.build_plan_prompt(_brief(), [(scene, scene.shots[0])])
    assert "He throws the ball" in asked and "never from in front of them" in asked
    before = shots.Shot("s0", "a", "x", 5, flow=shots.Flow("", "The ball flies right.", "cut"))
    assert "The ball flies right." in flow.build_plan_prompt(_brief(), [], before=before)


def test_only_a_usable_plan_is_kept() -> None:
    found = flow.parse_plan(
        {
            "shots": [
                {"shot": "s1", "opens": " He  runs ", "ends": "x" * 900, "join": "FADE"},
                {"shot": "s2", "opens": "", "ends": ""},
                {"shot": "s3", "opens": "a", "join": "wipe"},
                "s4",
            ]
        }
    )
    assert list(found) == ["s1", "s3"]
    assert found["s1"].opens == "He runs" and len(found["s1"].ends) == flow.MAX_TEXT
    assert found["s1"].join == "fade" and found["s3"].join == "cut"
    for raw in (None, "x", {}, {"shots": 3}):
        assert flow.parse_plan(raw) == {}


def test_the_plan_is_stored_and_reaches_the_video_model() -> None:
    planned = shots.Flow("He runs away from us.", "The ball nears his hands.", "fade")
    shot = shots.Shot("s1", "a", "The catch", 10, flow=planned)
    (row,) = records.shot_rows("p1", [shots.Scene("a", "A", [shot])])
    stored = {"id": "s1", "description": row[4], "metadata": row[-1]}
    assert stored["metadata"]["flow"]["join"] == "fade"
    prompt = shoot.shot_prompt(stored, _brief())
    assert "The clip opens like this: He runs away from us" in prompt
    assert "It ends like this: The ball nears his hands" in prompt
    assert "opens like this" not in shoot.shot_prompt({**stored, "metadata": {}}, _brief())


def test_a_new_description_drops_the_plan_for_the_old_one(db) -> None:
    pid = _locked(db)
    sid = storage_shots.get_shot_plan(None, pid)[0]["shots"][0]["id"]
    storage_shots.merge_shot_metadata(None, pid, sid, {"flow": {"opens": "old"}})
    storage_shots.edit_planned_shot(None, pid, sid, {"description": "Something else"}, "2026-12-29")
    shot = storage_shots.get_shot_plan(None, pid)[0]["shots"][0]
    assert not shot["metadata"].get("flow")


def test_long_films_are_planned_in_parts_that_know_each_other(monkeypatch) -> None:
    asked: list[str] = []

    async def call(_agent, prompt, _context):
        asked.append(prompt)
        return {"shots": [{"shot": f"s{i}", "opens": "o", "ends": f"e{i}"} for i in range(50)]}, "m"

    monkeypatch.setattr(studio_intake, "_call_json", call)
    scene = shots.Scene("a", "A", [shots.Shot(f"s{i}", "a", "x", 10) for i in range(50)])
    asyncio.run(studio_flow.plan_joins(_brief(), [scene]))
    assert len(asked) == 2 and "ENDS LIKE THIS: e39" in asked[1]
    assert scene.shots[49].flow.ends == "e49"
    asyncio.run(studio_flow.plan_joins(_brief(), [shots.Scene("b", "B", scene.shots[:1])]))
    assert len(asked) == 2  # one shot has no cut


# ---------------------------------------------------------------------------
# After the filming
# ---------------------------------------------------------------------------


def test_only_cuts_between_two_clips_are_looked_at() -> None:
    items = [_item("s1"), _item("s2", still=True), _item("s3"), _item("s4"), _item("s6")]
    plan = _plan("s1", "s2", "s3", "s4", "s5", "s6")  # s5 has no clip
    found = flow.meetings(edit.Cut(items=items, gaps=["s5"]), plan)
    assert [(m.before.shot_id, m.after.shot_id) for m in found] == [("s3", "s4")]


def test_the_pictures_are_taken_next_to_the_cut_and_inside_the_clip() -> None:
    item = _item("s1", 4.0, in_s=1.0)
    assert flow.ending_times(item) == [3.2, 3.8, 4.2, 4.6, 4.95]
    assert flow.opening_times(item) == [1.05, 1.4, 1.8, 2.2, 2.8]
    short = _item("s1", 0.5)
    assert min(flow.ending_times(short)) >= 0 and max(flow.opening_times(short)) <= 0.45


def test_a_cut_is_shown_from_both_sides() -> None:
    cut = flow.Meeting(_item("s1"), _item("s2", dialogue="Got it"))
    frame = {"at_s": 9.6, "b64": "AAAA"}
    prompt = flow.build_check_prompt(
        _brief(),
        [cut],
        {"s2": {"id": "s2", "description": "The catch", "metadata": {"flow": {"opens": "In air"}}}},
        {"s1": [frame]},
        {"s2": [{"at_s": 0.4, "b64": "BBBB"}]},
    )
    assert "Shot s1, 9.60s after it starts and 0.40s before it ends: [data:image/jpeg" in prompt
    assert "BBBB" in prompt and "Planned: In air" in prompt
    assert "Somebody speaks in s2: it can't be trimmed." in prompt


def test_what_is_kept_of_an_answer() -> None:
    long, talk = _item("s1", 10.0), _item("s2", 10.0, dialogue="Got it")
    cuts = [flow.Meeting(long, talk)] * 8
    rows = [
        _row(1, "trim", end_earlier_s=1.0, start_later_s=1.0),
        _row(2, "trim", end_earlier_s=9, start_later_s=0.5),
        _row(3, "soften", join="wipe"),
        _row(4, "soften", join="black"),
        _row(5, "retake", shot="s2", fix="From behind"),
        _row(6, "retake", shot="s9", fix="From behind"),
        _row(7, "explode"),
        _row(8, "trim", end_earlier_s="soon"),
    ]
    one, two, three, four, five, six, seven, eight = flow.parse_check({"cuts": rows}, cuts)
    assert one["verdict"] == "trim" and one["end_earlier_s"] == 1.0
    assert one["start_later_s"] == 0  # somebody speaks
    assert two["verdict"] == "flows"  # nine seconds are no trim
    assert three["join"] == "fade" and four["join"] == "black"
    assert five["shot"] == "s2" and five["fix"] == "From behind"
    assert six["verdict"] == "retake" and six["shot"] == ""  # a shot that is not at this cut
    assert seven["verdict"] == eight["verdict"] == "flows"
    for raw in (None, {}, {"cuts": []}, {"cuts": "x"}, {"cuts": [_row(9, "trim")]}):
        assert flow.parse_check(raw, cuts) is None


def test_a_short_clip_keeps_most_of_itself() -> None:
    cut = flow.Meeting(_item("s1", 2.0), _item("s2", 2.0))
    answer = {"cuts": [_row(1, "trim", end_earlier_s=1.5, start_later_s=1.5)]}
    (row,) = flow.parse_check(answer, [cut])
    assert row["end_earlier_s"] == row["start_later_s"] == 0.4


def _report(**over):
    cut = flow.Meeting(_item("s1"), _item("s2"))
    (row,) = flow.parse_check({"cuts": [_row(1, **over)]}, [cut])
    return {"cuts": [row]}


def test_a_trim_or_a_softer_join_is_put_into_the_film() -> None:
    cut = edit.Cut(items=[_item("s1"), _item("s2"), _item("s3")], gaps=[])
    trimmed = flow.smooth(cut, _report(verdict="trim", end_earlier_s=1, start_later_s=0.5), [])
    assert [(i.in_s, i.duration_s) for i in trimmed.items] == [(0, 9), (0.5, 9.5), (0, 10)]
    softened = flow.smooth(cut, _report(verdict="soften", join="black"), _plan("s3", s3="fade"))
    assert [i.enter for i in softened.items][1:] == ["black", "fade"]
    # The clip was replaced: what was found at its cut no longer holds.
    other = edit.Cut(items=[_item("s1"), _item("s2", asset_id="new")], gaps=[])
    report = _report(verdict="trim", end_earlier_s=1)
    assert flow.smooth(other, report, []).items[0].duration_s == 10
    assert flow.smooth(cut, None, []) == cut


def test_a_break_joins_the_orders_of_the_other_reviewers() -> None:
    cuts = _report(verdict="retake", shot="s2", fix="From behind")["cuts"]
    alone = flow.with_the_cuts({}, cuts)["s2"]
    assert alone.fix == "From behind" and alone.movement == BALL and alone.method == "refilm"
    agreed = {"s2": retakes.Fix(fix="White paws", why="A hand."), "s3": retakes.Fix(fix="x")}
    both = flow.with_the_cuts(agreed, cuts)
    assert both["s2"].fix == "White paws From behind" and both["s2"].why == "A hand."
    assert both["s3"] == agreed["s3"]
    assert flow.with_the_cuts({}, _report(verdict="trim", end_earlier_s=1)["cuts"]) == {}


class _Crew(_Talking):
    """Every clip passes by itself; the Flow Master answers ``cuts``."""

    def __init__(self, cuts):
        super().__init__({}, {"summary": "", "between_shots": [], "fixes": []})
        self.cuts, self.looked = cuts, []

    async def model(self, **kwargs):
        if kwargs["agent_id"] == studio_flow.FLOW_MASTER_AGENT_ID:
            self.looked.append(kwargs["prompt"])
            if isinstance(self.cuts, Exception):
                raise self.cuts
            return self.cuts, "gemini", "g", "r"
        return await super().model(**kwargs)


def _check(pid, studio, provider):
    return asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(provider)))


@pytest.fixture
def filmed(db, storage, monkeypatch):
    def start(cuts):
        studio, provider = _Crew(cuts), _Provider()
        monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
        pid = _locked(db)
        _film(pid, provider)
        return pid, studio, provider

    return start


def test_a_small_jump_is_trimmed_and_nothing_is_paid(filmed) -> None:
    pid, studio, provider = filmed({"cuts": [_row(1, "trim", start_later_s=0.3)]})
    made = len(provider.requests)
    report = _check(pid, studio, provider)
    assert report["status"] == "passed" and len(provider.requests) == made
    production = sp.get_production(None, pid)
    kept = production["metadata"]["flow"]
    assert kept["status"] == "checked" and kept["cuts"][0]["start_later_s"] == 0.3
    # The draft that the other reviewers watched is already cut that way.
    assert studio.specs[-1]["clips"][1]["duration_s"] == pytest.approx(90 / 4 - 0.3)
    asked = len(studio.looked)
    _check(pid, studio, provider)
    known = {(c["before"], c["after"]) for c in kept["cuts"]}
    # Cuts with an answer are not looked at again.
    assert all(
        f"from shot {a} to shot {b}" not in p for a, b in known for p in studio.looked[asked:]
    )


def test_a_break_at_a_cut_waits_for_a_person(filmed) -> None:
    pid, studio, provider = filmed({"cuts": []})
    second = [s["id"] for scene in storage_shots.get_shot_plan(None, pid) for s in scene["shots"]][
        1
    ]
    studio.cuts = {"cuts": [_row(1, "retake", shot=second, fix="He is seen from behind")]}
    made = len(provider.requests)
    report = _check(pid, studio, provider)
    assert len(provider.requests) == made
    (decision,) = report["decisions"]
    assert decision["shot_id"] == second and decision["reason"] == studio_qc.AT_A_CUT
    assert BALL in decision["issues"]


@pytest.mark.parametrize("answer", [None, RuntimeError("no model")])
def test_a_look_that_fails_does_not_stop_the_film(filmed, answer) -> None:
    pid, studio, provider = filmed(answer)
    assert _check(pid, studio, provider)["status"] == "passed"
    kept = sp.get_production(None, pid)["metadata"]["flow"]
    assert kept["status"] == "not_checked" and kept["reason"] and kept["cuts"] == []
