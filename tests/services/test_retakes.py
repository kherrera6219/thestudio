"""New takes: what they change, what they go on from, and what the client may say about them."""

from __future__ import annotations

import asyncio
import dataclasses
import importlib

import pytest
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_qc import GOOD, _redo, _Studio
from test_studio_shoot import _locked, _Provider, _registry, storage  # noqa: F401

retakes = importlib.import_module("orchestrator.studio.retakes")
shoot_plan = importlib.import_module("orchestrator.studio.shoot")
qc = importlib.import_module("orchestrator.studio.qc")
direction = importlib.import_module("orchestrator.studio.direction")
length = importlib.import_module("orchestrator.studio.story_length")
producer = importlib.import_module("orchestrator.studio.producer")
media = importlib.import_module("orchestrator.studio.media_providers")
gemini = importlib.import_module("orchestrator.studio.providers.gemini")
sp = importlib.import_module("orchestrator.storage_productions")
shots_db = importlib.import_module("orchestrator.storage_shots")
takes_db = importlib.import_module("orchestrator.storage_takes")
studio_qc = importlib.import_module("orchestrator.studio_qc")
fix_plans = importlib.import_module("orchestrator.studio_fix_plan")
choices = importlib.import_module("orchestrator.studio_clip_choice")
intake = importlib.import_module("orchestrator.studio_intake")
render_client = importlib.import_module("orchestrator.render_client")
llm = importlib.import_module("orchestrator.llm_delegation")

VIDEO = media.MediaKind.VIDEO
WHITE = {
    **_redo("make the boat white"),
    "why": "The boat is brown.",
    "keep": "the rain",
    "method": "change",
}


def _shot(sid: str, place: str = "harbor", **metadata) -> dict:
    return {"id": sid, "description": f"Pip {sid}", "location": place, "metadata": metadata}


# ---------------------------------------------------------------------------
# Pure rules
# ---------------------------------------------------------------------------


def test_shots_in_one_place_go_on_from_each_other() -> None:
    plan = [
        {"id": "a", "shots": [_shot("1"), _shot("2", left_out=True), _shot("3")]},
        {"id": "b", "shots": [_shot("4"), _shot("5", "street"), _shot("6", "")]},
        {"id": "c", "shots": [_shot("7", ""), _shot("8", "")]},
    ]
    before = retakes.follows(plan)
    assert before == {"3": "1", "4": "3", "8": "7"}
    shots = [s for scene in plan for s in scene["shots"] if s["id"] != "2"]
    order = [[s["id"] for s in chain] for chain in retakes.chains(shots, before)]
    assert order == [["1", "3", "4"], ["5"], ["6"], ["7", "8"]]


def test_an_order_belongs_to_the_shot_as_it_was_written() -> None:
    shot = _shot("1")
    kept = retakes.order(shot, "clip", retakes.Fix(fix="white", method="x"), by="review")
    assert kept["method"] == "refilm"
    shot["metadata"][retakes.RETAKE] = kept
    assert retakes.current(shot) == kept
    assert retakes.current({**shot, "description": "Pip sinks"}) is None


@pytest.mark.parametrize(
    ("wanted", "clip", "method"),
    [
        ("change", {"duration_s": 5}, "change"),
        ("refilm", {"duration_s": 5}, "refilm"),
        ("change", {"duration_s": 12}, "refilm"),
        ("change", {"duration_s": 5, "metadata": {"repair_of": "old"}}, "refilm"),
        ("change", None, "refilm"),
    ],
)
def test_a_clip_is_changed_once_and_only_when_it_can_be(wanted, clip, method) -> None:
    assert retakes.method_for(wanted, clip, longest_s=10) == method


def test_small_faults_do_not_cost_a_new_take() -> None:
    answer = {"scores": GOOD, "issues": [], "minor": ["a drop hangs"], "verdict": "redo"}
    review = qc.parse_review("s1", answer)
    assert review.verdict == qc.PASS and review.minor == ["a drop hangs"]
    assert qc.parse_review("s1", {**answer, "issues": ["two boats"]}).verdict == qc.REDO
    low = {**answer, "scores": {**GOOD, "brief_match": 3}}
    assert qc.parse_review("s1", low).verdict == qc.REDO


def test_pictures_that_caused_a_fault_stay_out_of_the_next_take() -> None:
    shot = {**_shot("1"), "characters": ["Pip"]}
    pictures = {"character:pip": {"asset_id": "p"}, "location:harbor": {"asset_id": "h"}}
    assert len(shoot_plan.shot_references(shot, pictures)) == 2
    fix = retakes.Fix(leave_out=["location:harbor"])
    shot["metadata"][retakes.RETAKE] = retakes.order(shot, "c", fix, by="review")
    assert shoot_plan.shot_references(shot, pictures) == [{"asset_id": "p"}]


def test_each_picture_is_tagged_with_its_own_character() -> None:
    images = [
        {"subject": "character:red", "name": "Red", "about": "rust-red armor"},
        {"subject": "character:black", "name": "Black Centurion", "about": "coal-black"},
        {"subject": "location:hill"},
    ]
    before = {"bytesBase64Encoded": "AA==", "mimeType": "image/jpeg"}
    request = media.MediaRequest(
        kind=VIDEO, prompt="", options={"reference_images": images, media.PREVIOUS_FRAME: before}
    )
    shown = gemini._shown_from(request)
    assert [i["subject"] for i in shown] == ["character:red", "character:black", "previous_frame"]
    text = gemini._with_reference_tags("Redness. Red meets Black Centurion. Red bows.", shown)
    assert text.startswith(
        "Redness. Red <IMAGE_REF_0> meets Black Centurion <IMAGE_REF_1>. Red bows."
    )
    assert "<IMAGE_REF_0> shows only the character Red (rust-red armor)." in text
    assert "<IMAGE_REF_2> is the last picture of the shot before" in text
    assert "different characters" in text


# ---------------------------------------------------------------------------
# The length that fits the story
# ---------------------------------------------------------------------------


def test_a_length_that_no_clips_add_up_to_is_moved_and_said(monkeypatch) -> None:
    async def told(*_args):
        return {"reply": "Lovely.", "brief_updates": {"target_runtime_s": 18}, "questions": []}, "m"

    monkeypatch.setattr(intake, "_call_json", told)
    turn = asyncio.run(intake.producer_turn(brief={}, message="18 seconds", history=[]))
    assert turn.brief["target_runtime_s"] == 20
    assert "20 seconds instead of 18" in turn.reply and "10 to 15 seconds" in turn.reply
    fine = producer.finish_turn(
        current={"target_runtime_s": 25}, updates={}, reply="Fine.", questions=[], source="model"
    )
    assert fine.reply == "Fine." and fine.brief["target_runtime_s"] == 25


def test_a_story_that_does_not_fit_gets_lengths_with_prices(monkeypatch) -> None:
    async def told(*_args):
        return {
            "reply": "Ants! I love it.",
            "brief_updates": {"target_runtime_s": 15, "logline": "Ants fight"},
            "questions": [{"id": "target_runtime_s", "question": "How long?"}],
            "moments": 7,
        }, "g/m"

    monkeypatch.setattr(intake, "_call_json", told)
    turn = asyncio.run(intake.producer_turn(brief={}, message="15 seconds of ants", history=[]))
    (card,) = turn.questions
    assert card["id"] == "target_runtime_s" and "about 7 moments" in turn.reply
    first, between, best = card["options"]
    assert first.startswith("15 seconds, as you asked (about $")
    assert between.startswith("20 seconds (") and best.startswith("30 seconds (")
    assert best == card["recommended_default"]
    assert producer.answer_updates({"target_runtime_s": best}) == {"target_runtime_s": 30}
    assert producer.answer_updates({"target_runtime_s": first}) == {"target_runtime_s": 15}
    said = [{"role": "producer", "content": turn.reply}]
    # A new tight one that the person types is a new question.
    longer = {**turn.brief, "target_runtime_s": 20}
    typed = asyncio.run(intake.producer_turn(brief=longer, message="make it 15", history=said))
    assert "15 seconds is tight" in typed.reply

    # A length picked on the Producer's own card is offered a better one too. The model says
    # nothing of the length then, because the card's answer is in the brief already.
    async def carded(*_args):
        return {"reply": "Got it.", "brief_updates": {}, "questions": [], "moments": 6}, "g/m"

    monkeypatch.setattr(intake, "_call_json", carded)
    card_pick = asyncio.run(
        intake.producer_turn(
            brief={"logline": "One play"},
            message="15 seconds",
            history=[{"role": "producer", "content": "How long?"}],
            answers={"target_runtime_s": "15 seconds"},
        )
    )
    assert card_pick.questions[0]["options"][-1].startswith("25 seconds (")
    # What the person picks on the length card is their decision, so nobody asks twice.
    for picked in (None, {"target_runtime_s": first}, {"target_runtime_s": between}):
        again = asyncio.run(
            intake.producer_turn(brief=turn.brief, message="ok", history=said, answers=picked)
        )
        assert "moments" not in again.reply
    assert not length.is_tight(30, 7) and not length.is_tight(15, 0)
    assert [length.moments(raw) for raw in (None, "x", -1, 900, 4)] == [0, 0, 0, 0, 4]


# ---------------------------------------------------------------------------
# Filming
# ---------------------------------------------------------------------------


def _one_place(pid: str, count: int = 4) -> None:
    shots_db.replace_shot_plan(
        None,
        pid,
        [
            {
                "id": "sc1",
                "title": "One",
                "shots": [
                    {
                        "id": f"s{i}",
                        "description": f"Pip shot {i}",
                        "duration_s": 3.0,
                        "characters": ["Pip"],
                        "location": "Flooded street",
                    }
                    for i in range(count)
                ],
            }
        ],
    )


def _shots(pid: str) -> dict[str, dict]:
    return {s["id"]: s for scene in shots_db.get_shot_plan(None, pid) for s in scene["shots"]}


def _run(pid: str, provider, studio) -> dict:
    return asyncio.run(
        studio_qc.run_production(None, pid, {}, registry=_registry(provider), client=studio)
    )


@pytest.fixture
def set_up(db, storage, monkeypatch):
    def start(verdicts: dict, count: int = 4):
        studio = _Studio(verdicts)
        monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
        monkeypatch.setattr(render_client, "default_client", lambda: studio)
        pid = _locked(db)
        _one_place(pid, count)
        return pid, _Provider(), studio

    return start


def _videos(provider) -> list:
    return [r for r in provider.requests if r.kind is VIDEO]


def test_each_shot_goes_on_from_the_one_before(set_up) -> None:
    pid, provider, studio = set_up({})
    _run(pid, provider, studio)
    first, *others = _videos(provider)
    assert media.PREVIOUS_FRAME not in first.options
    assert all(r.options[media.PREVIOUS_FRAME]["bytesBase64Encoded"] == "AAAA" for r in others)
    assert [r.prompt[:10] for r in _videos(provider)] == [f"Pip shot {i}" for i in range(4)]
    (take,) = takes_db.list_takes(None, pid, "s2")
    assert take["metadata"]["follows"] == "s1"


def test_a_failed_clip_is_changed_and_the_reason_is_kept(set_up) -> None:
    pid, provider, studio = set_up({"s1": [WHITE, {"scores": GOOD}]})
    _run(pid, provider, studio)
    change = _videos(provider)[-1]
    assert change.options == {media.EDIT_VIDEO: b"bytes-Pip shot"}
    assert change.prompt.startswith("make the boat white. Keep as it is: the rain. Keep every")
    old, new = takes_db.list_takes(None, pid, "s1")
    assert new["metadata"]["repair_of"] == old["asset_id"]
    assert new["metadata"]["why"] == "The boat is brown."
    assert new["metadata"]["wrong"] == ["boat missing"]
    assert _shots(pid)["s1"]["status"] == "generated"


def test_a_clip_that_can_not_be_changed_is_filmed_again(set_up) -> None:
    pid, provider, studio = set_up({"s1": [WHITE, {"scores": GOOD}]})
    provider.reject = {"make the boat white. Keep as"}
    _run(pid, provider, studio)
    tried, filmed = _videos(provider)[-2:]
    assert media.EDIT_VIDEO in tried.options and media.EDIT_VIDEO not in filmed.options
    assert "Fix from review: make the boat white" in filmed.prompt
    assert "Keep from the last take: the rain" in filmed.prompt
    assert [t["status"] for t in takes_db.list_takes(None, pid, "s1")] == [
        "succeeded",
        "failed",
        "succeeded",
    ]


def test_when_most_clips_fail_the_client_reads_why_first(set_up) -> None:
    pid, provider, studio = set_up({f"s{i}": [WHITE] for i in range(3)})
    report = _run(pid, provider, studio)
    assert report["status"] == "needs_decision" and len(_videos(provider)) == 4
    assert {d["reason"] for d in report["qc"]["decisions"]} == {studio_qc.MOST_FAILED}
    plan = asyncio.run(fix_plans.fix_plan(None, pid, _registry(provider)))
    shot = plan["shots"][0]
    assert (shot["why"], shot["issues"], shot["fix"]) == (
        "The boat is brown.",
        ["boat missing"],
        "make the boat white",
    )
    assert shot["method"] == "change" and shot["keep"] == "the rain" and shot["has_clip"]


UNSAFE = {"scores": {**GOOD, "safety": 2}, "issues": ["a swoosh"], "fix": "plain trousers"}


def test_clips_that_wait_for_a_person_count_as_failed_too(set_up) -> None:
    pid, provider, studio = set_up({"s0": [UNSAFE], "s1": [UNSAFE], "s2": [WHITE]})
    report = _run(pid, provider, studio)
    assert len(_videos(provider)) == 4  # s2 is not made again by itself while two others wait
    reasons = [d["reason"] for d in report["qc"]["decisions"]]
    assert sorted(reasons) == sorted(["safety", "safety", studio_qc.MOST_FAILED])


def test_no_new_take_is_started_that_the_cap_does_not_cover(set_up, monkeypatch) -> None:
    pid, provider, studio = set_up({"s1": [WHITE]})
    monkeypatch.setattr(
        fix_plans.storage_spend,
        "production_budget",
        lambda *_: {"left_usd": 0.01, "monthly_left_usd": None, "cost_cap_usd": 8},
    )
    report = _run(pid, provider, studio)
    assert len(_videos(provider)) == 4
    assert [d["reason"] for d in report["qc"]["decisions"]] == [studio_qc.NO_MONEY]


def test_what_was_seen_in_a_clip_is_not_overruled_by_those_who_saw_the_draft() -> None:
    qc = studio_qc.rules
    seen = qc.ShotReview("s1", issues=["a human defender"], why="He throws well.", method="change")
    fix = retakes.Fix(fix="a cat defender", why="He never throws.", wrong=["no throw"])
    qc.agree(seen, dataclasses.replace(fix, method="refilm"))
    assert (seen.fix, seen.why) == ("a cat defender", "He throws well.")
    assert (seen.issues, seen.method) == (["a human defender"], "change")


# ---------------------------------------------------------------------------
# What the client says
# ---------------------------------------------------------------------------


def _choose(pid: str, shot: str, choice: str, note: str = "") -> dict:
    return asyncio.run(choices.choose(None, pid, shot, choice, note))


def test_the_client_accepts_changes_refilms_and_leaves_out(set_up) -> None:
    pid, provider, studio = set_up({f"s{i}": [WHITE, {"scores": GOOD}] for i in range(4)})
    _run(pid, provider, studio)
    made = len(_videos(provider))
    asyncio.run(choices.set_film_note(None, pid, " More rain. "))
    _choose(pid, "s0", "accept")
    _choose(pid, "s1", "change", "a red sail")
    _choose(pid, "s2", "refilm", "from above")
    _choose(pid, "s3", "leave_out")
    shots = _shots(pid)
    assert shots["s0"]["status"] == "approved" and shots["s0"]["metadata"]["qc"]["accepted"]
    plan = asyncio.run(fix_plans.fix_plan(None, pid, _registry(provider)))
    assert [(s["shot_id"], s["reason"], s["note"]) for s in plan["shots"]] == [
        ("s1", "client", "a red sail"),
        ("s2", "client", "from above"),
    ]
    assert plan["left_out"][0]["shot_id"] == "s3" and plan["client_note"] == "More rain."

    assert _run(pid, provider, studio)["status"] == "in_review"
    change, again = sorted(
        _videos(provider)[made:], key=lambda r: media.EDIT_VIDEO not in r.options
    )
    assert "The client asks: More rain. The client asks: a red sail" in change.prompt
    assert "The client asks: from above" in again.prompt and media.EDIT_VIDEO not in again.options
    # Nobody reviewed the accepted clip again, and the shot left out is not in the cut.
    assert studio.reviews == {"s0": 1, "s1": 2, "s2": 2, "s3": 1}
    assert len(studio.specs[-1]["clips"]) == 3


def test_choices_that_make_no_sense_are_refused(set_up) -> None:
    pid, provider, studio = set_up({}, count=1)
    refuse = sp.pr.ProductionError
    for choice in ("accept", "change", "leave_out"):
        with pytest.raises(refuse):
            _choose(pid, "s0", choice)
    with pytest.raises(LookupError):
        _choose(pid, "nope", "refilm")
    with pytest.raises(LookupError):
        asyncio.run(choices.set_film_note(None, "nope", "x"))
    _run(pid, provider, studio)
    with pytest.raises(refuse):  # the cut is at its screening
        _choose(pid, "s0", "refilm")


def test_a_shot_can_come_back(set_up) -> None:
    pid, _provider, _studio = set_up({})
    _choose(pid, "s1", "leave_out")
    assert shoot_plan.left_out(_shots(pid)["s1"])
    _choose(pid, "s1", "put_back")
    assert not shoot_plan.left_out(_shots(pid)["s1"])


def test_choice_routes(client, set_up) -> None:
    pid, _provider, _studio = set_up({})
    base = f"/internal/productions/{pid}"
    assert client.post(f"{base}/film-note", json={"text": "rain"}).json()["text"] == "rain"
    assert client.post(f"{base}/shots/s1/choice", json={"choice": "refilm"}).status_code == 200
    assert client.post(f"{base}/shots/s1/choice", json={"choice": "burn"}).status_code == 422
    assert client.post(f"{base}/shots/s1/choice", json={"choice": "accept"}).status_code == 409
    jobs = importlib.import_module("orchestrator.storage_jobs")
    held = jobs.claim(None, pid, "pipeline", owner="another process")
    assert client.post(f"{base}/film-note", json={"text": "x"}).status_code == 409
    jobs.finish(None, held, "failed", error="x")


def test_the_note_reaches_the_reviewers() -> None:
    brief = direction.directed_brief(
        {"title": "x", "brief": {}, "metadata": {"client_note": {"text": "more rain", "at": ""}}}
    )
    assert "client_note" not in brief.to_dict()
    shot = _shot("1", client_note="a red sail")
    prompt = qc.build_review_prompt(
        brief, shot, frames=[], references=[], before={"b64": "BB"}, audio_b64="CC"
    )
    assert "more rain" in prompt and "a red sail" in prompt
    assert "How the shot before it ends" in prompt and "[data:audio/mpeg;base64,CC]" in prompt
