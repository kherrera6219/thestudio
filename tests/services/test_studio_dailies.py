"""The draft of an unfinished film, the reviewers' shared notes, and the plan for what is redone."""

from __future__ import annotations

import asyncio
import importlib
import threading

import pytest
from test_studio_crew import _use
from test_studio_productions import client, db, pg_dsn  # noqa: F401
from test_studio_qc import GOOD, _redo, _Studio
from test_studio_shoot import _locked, _Provider, _registry, storage  # noqa: F401

dailies = importlib.import_module("orchestrator.studio.dailies")
edit = importlib.import_module("orchestrator.studio.edit")
cost = importlib.import_module("orchestrator.studio.cost")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
storage_spend = importlib.import_module("orchestrator.storage_spend")
storage_policy = importlib.import_module("orchestrator.studio.storage_policy")
activity = importlib.import_module("orchestrator.studio.activity")
intake = importlib.import_module("orchestrator.studio_intake")
viewing = importlib.import_module("orchestrator.studio_viewing")
studio_dailies = importlib.import_module("orchestrator.studio_dailies")
studio_fix_plan = importlib.import_module("orchestrator.studio_fix_plan")
studio_qc = importlib.import_module("orchestrator.studio_qc")
studio_shot_review = importlib.import_module("orchestrator.studio_shot_review")
render_client = importlib.import_module("orchestrator.render_client")
gen = importlib.import_module("orchestrator.studio_generation")
llm = importlib.import_module("orchestrator.llm_delegation")

UNSAFE = {"scores": {**GOOD, "safety": 1}, "issues": ["a real logo"], "fix": "no logo"}
AGREED = {
    "summary": "Pip changes color. The new takes keep Pip white.",
    "between_shots": ["Pip is white in s0 and grey in s1"],
    "fixes": [
        {"shot_id": "s1", "fix": "Pip is white paper"},
        {"shot_id": "s0", "fix": "not a failed shot"},
    ],
}


def _film(pid: str, provider=None) -> None:
    shoot = studio_qc.studio_shoot.run_shoot(
        None, pid, {}, registry=_registry(provider or _Provider())
    )
    assert asyncio.run(shoot)["status"] == "complete"


def _meta(pid: str) -> dict:
    return sp.get_production(None, pid)["metadata"]


class _Talking(_Studio):
    """The scripted reviewer also answers when the reviewers compare notes."""

    def __init__(self, verdicts, agreed=None):
        super().__init__(verdicts)
        self.agreed, self.compared = agreed, []

    async def model(self, **kwargs):
        if "You lead the quality check" in kwargs["prompt"]:
            self.compared.append(kwargs["prompt"])
            return self.agreed, "gemini", "g", "r"
        if kwargs["agent_id"] == "STUDIO-22-MIX-REVIEWER":
            return (
                {"scores": {"edit": 6, "captions": 8}, "notes": ["s2 is loud"]},
                "gemini",
                "g",
                "r",
            )
        return await super().model(**kwargs)


def test_only_failed_shots_get_an_agreed_fix() -> None:
    notes = dailies.parse(AGREED, ["s1"])
    assert notes.fixes["s1"].fix == "Pip is white paper" and notes.between_shots
    assert list(notes.fixes) == ["s1"]
    for raw in (None, "x", {}, {"fixes": "x", "between_shots": 3}, {"fixes": [None, {}]}):
        assert dailies.parse(raw, ["s1"]) is None
    order = [("s0", 2.0), ("s1", 3.0)]
    assert [dailies.shot_at(order, t) for t in (0, 1.9, 2.0, 4.9, 9)] == [
        "s0",
        "s0",
        "s1",
        "s1",
        "s1",
    ]
    assert dailies.shot_at([], 1) == ""


def test_every_cut_is_seen_from_both_sides() -> None:
    cut = [("s0", 2.0), ("s1", 3.0)]
    assert dailies.frame_times(cut) == [0.1, 1.0, 1.9, 2.1, 3.5, 4.9]
    assert dailies.frame_times(cut, middles=False) == [0.1, 1.9, 2.1, 4.9]
    assert dailies.frame_times([]) == []
    many = dailies.frame_times([(f"s{i}", 2.0) for i in range(100)])
    assert len(many) == dailies.MAX_FRAMES
    assert many[:2] == [1.9, 2.1]  # the end of one shot and the start of the next
    assert many == sorted(many)


def _throw(**order):
    fix = {"shot_id": "s2", "fix": "seen from behind", "why": "He runs up to the ball.", **order}
    return {"summary": "", "between_shots": [], "fixes": [fix]}


def test_a_clip_that_breaks_the_story_at_a_cut_waits_for_a_person(db, storage, monkeypatch) -> None:
    studio = _Talking({}, _throw(movement="the ball waits ahead of the catcher"))
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    provider = _Provider()
    _film(pid, provider)
    made = len(provider.requests)
    report = asyncio.run(
        studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(provider))
    )
    assert len(provider.requests) == made  # nothing is filmed again by itself
    (decision,) = report["decisions"]
    assert decision["shot_id"] == "s2" and decision["reason"] == studio_qc.AT_A_CUT
    assert decision["issues"] == ["the ball waits ahead of the catcher"]
    draft = asyncio.run(studio_dailies.make_draft(None, pid, client=studio))
    assert draft["rejected"] == ["s2"] and studio.renders == 1
    shot = next(s for s in storage_shots.get_shot_plan(None, pid)[0]["shots"] if s["id"] == "s2")
    assert shot["status"] == "rejected" and shot["metadata"]["qc"]["verdict"] == "escalate"
    assert shot["metadata"]["retake"]["method"] == "refilm"


def test_a_clip_that_passed_is_not_sent_back_for_its_looks(db, storage, monkeypatch) -> None:
    studio = _Talking({}, _throw())
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    provider = _Provider()
    _film(pid, provider)
    report = asyncio.run(
        studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(provider))
    )
    assert report["status"] == "passed" and len(studio.compared) == 1
    # The same clips again: nobody has to watch the draft a second time.
    asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(provider)))
    assert len(studio.compared) == 1


def test_reviewers_compare_notes_before_a_shot_is_filmed_again(db, storage, monkeypatch) -> None:
    studio = _Talking({"s1": [_redo(), {"scores": GOOD}]}, AGREED)
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    provider = _Provider()
    _film(pid, provider)
    report = asyncio.run(
        studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(provider))
    )
    # Watched again with the new take in it.
    assert report["status"] == "passed" and len(studio.compared) == 2
    prompt = studio.compared[0]
    assert "Sent back: s1." in prompt and "s2 is loud" in prompt
    assert "found: boat missing | proposed fix: show the star" in prompt
    assert "shot s0: [data:image/jpeg;base64,AAAA]" in prompt
    again = [r.prompt for r in provider.requests if "Fix from review" in r.prompt]
    assert len(again) == 1 and "Fix from review: Pip is white paper" in again[0]
    kept = _meta(pid)["dailies"]
    assert kept["status"] == "compared" and kept["film_notes"] == ["s2 is loud"]


def test_a_shot_that_waits_for_a_person_gets_the_agreed_fix_too(db, storage, monkeypatch) -> None:
    studio = _Talking({"s1": [UNSAFE]}, AGREED)
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    report = asyncio.run(
        studio_qc.run_production(None, pid, {}, registry=_registry(_Provider()), client=studio)
    )
    assert report["status"] == "needs_decision"
    shot = next(s for s in storage_shots.get_shot_plan(None, pid)[0]["shots"] if s["id"] == "s1")
    assert shot["status"] == "rejected"
    assert shot["metadata"]["qc_feedback"].startswith("Pip is white paper Avoid: a real logo")


@pytest.mark.parametrize("trouble", ["silent", "cap", "broken", "no_render"])
def test_trouble_with_the_shared_notes_never_ends_the_run(
    db, storage, monkeypatch, trouble
) -> None:
    studio = _Talking({"s1": [_redo(), {"scores": GOOD}]})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    _film(pid)

    async def mix(*_args):
        raise {
            "cap": storage_spend.SpendRefused("full", scope="production"),
            "broken": KeyError("x"),
        }[trouble]

    async def no_render(_payload):
        raise render_client.RenderFailed("down")

    if trouble in {"cap", "broken"}:
        monkeypatch.setattr(studio_dailies.studio_final, "review_mix", mix)
    if trouble == "no_render":
        studio.render = no_render
    report = asyncio.run(
        studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(_Provider()))
    )
    assert report["status"] == "passed" and report["redos"] == {"s1": 1}
    kept = _meta(pid).get("dailies")
    if trouble == "no_render":
        assert kept is None
    else:
        assert kept["status"] == "not_compared" and kept["reason"]


def test_clips_are_reviewed_side_by_side(db, storage, monkeypatch) -> None:
    pid = _locked(db)
    studio = _Studio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    _film(pid)
    together = asyncio.Barrier(4)
    review = studio_shot_review.review_shot

    async def wait_for_the_others(*args, **kwargs):
        async with asyncio.timeout(20):
            await together.wait()  # nobody gets past it alone
        return await review(*args, **kwargs)

    monkeypatch.setattr(studio_shot_review, "review_shot", wait_for_the_others)
    report = asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio))
    assert report["status"] == "passed"
    assert [r["shot_id"] for r in report["reviews"]] == ["s0", "s1", "s2", "s3"]


def test_a_reviewer_without_money_waits_for_the_others(db, storage, monkeypatch) -> None:
    pid = _locked(db)
    studio = _Studio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    _film(pid)
    review, refused = studio_shot_review.review_shot, []

    async def tight(settings, production_id, shot, *args, **kwargs):
        if shot["id"] == "s0" and not refused:
            refused.append(shot["id"])
            raise storage_spend.SpendRefused("held by the others", scope="production")
        return await review(settings, production_id, shot, *args, **kwargs)

    monkeypatch.setattr(studio_shot_review, "review_shot", tight)
    report = asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio))
    assert refused and report["counts"]["pass"] == 4


def test_the_draft_shows_rejected_clips_and_is_made_once(db, storage, monkeypatch) -> None:
    studio = _Studio()
    _use(monkeypatch, {})
    pid = _locked(db)
    with pytest.raises(sp.pr.ProductionError, match="no clip"):
        asyncio.run(studio_dailies.make_draft(None, pid, client=studio))
    assert asyncio.run(studio_dailies.draft_or_none(None, pid, client=studio)) is None
    with pytest.raises(LookupError):
        asyncio.run(studio_dailies.make_draft(None, "missing", client=studio))
    _film(pid)
    storage_shots.set_shot_status(None, pid, "s1", "rejected")
    draft = asyncio.run(studio_dailies.make_draft(None, pid, client=studio))
    assert draft["rejected"] == ["s1"] and draft["missing"] == [] and len(draft["parts"]) == 4
    spec = studio.specs[0]
    assert len(spec["clips"]) == 4 and (spec["width"], spec["height"]) == (1080, 1920)
    assert asyncio.run(studio_dailies.make_draft(None, pid, client=studio)) == draft
    assert studio.renders == 1
    asset = storage_assets.get_asset(None, pid, draft["asset_id"])
    assert (asset["kind"], asset["role"], asset["cost_usd"]) == ("video", "draft", 0)
    # It is no master: nothing can be approved, and the film can still change its shape.
    assert not storage_assets.list_assets(None, pid, kind="master")


def test_a_draft_keeps_the_shape_that_was_filmed() -> None:
    upright = edit.masters_for(["tiktok"])[0]
    wide = {"metadata": {"provider_metadata": {"aspect_ratio": "16:9"}}}
    tall = {"metadata": {"provider_metadata": {"aspect_ratio": "9:16"}}}
    assert studio_dailies._as_filmed(upright, [wide, wide, tall]).width == 1920
    assert studio_dailies._as_filmed(upright, [{}, {}]).height == 1920
    film = edit.masters_for(["film_master"])[0]
    assert studio_dailies._as_filmed(film, [wide]).width == 1920


def test_only_the_newest_draft_is_kept() -> None:
    made = [
        {"asset_id": n, "kind": "video", "role": "draft", "uri": f"s3://b/{n}", "created_at": at}
        for n, at in (("old", "2026-12-28T01:00:00Z"), ("new", "2026-12-28T02:00:00Z"))
    ]
    assert list(storage_policy.unused_assets(made, [], {})) == ["old"]


def test_the_plan_says_what_is_filmed_again_and_for_how_much(db, storage, monkeypatch) -> None:
    studio = _Studio({"s1": [UNSAFE]})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db, cap=9.0)
    registry = _registry(_Provider())
    fresh = asyncio.run(studio_fix_plan.fix_plan(None, pid, registry))
    assert [s["reason"] for s in fresh["shots"]] == ["new"] * 4
    asyncio.run(studio_qc.run_production(None, pid, {}, registry=registry, client=studio))
    plan = asyncio.run(studio_fix_plan.fix_plan(None, pid, registry))
    (shot,) = plan["shots"]
    assert shot["shot_id"] == "s1" and shot["reason"] == "review"
    assert shot["issues"] == ["a real logo"] and shot["fix"].startswith("no logo")
    # One clip and one sound at $0.50 each, the rights check and the review of 22.5 seconds.
    assert shot["usd"] == pytest.approx(1.0 + 0.15 + 0.23, abs=0.011)
    # And what comes after it: the reviewers' look at the draft, the music and the last reviews.
    assert plan["reviews_usd"] == 0.5 and plan["finishing_usd"] > 0.5
    assert plan["total_usd"] == pytest.approx(
        shot["usd"] + plan["reviews_usd"] + plan["finishing_usd"]
    )
    assert plan["draft"]["rejected"] == ["s1"]
    storage_shots.merge_shot_metadata(None, pid, "s1", {"qc_feedback": ""})
    refused = asyncio.run(studio_fix_plan.fix_plan(None, pid, registry))
    assert refused["shots"][0]["reason"] == "refused" and refused["shots"][0]["issues"] == [
        "safety"
    ]
    with pytest.raises(LookupError):
        asyncio.run(studio_fix_plan.fix_plan(None, "missing", registry))


def test_the_cap_the_plan_needs() -> None:
    # The first real film: $6.99 of $10 spent, and seven clips to film again.
    assert studio_fix_plan._cap(10, 3.01, 3.6) == 12
    assert studio_fix_plan._cap(15, 8.01, 3.6) is None
    assert studio_fix_plan._cap(None, None, 3.6) is None
    assert studio_fix_plan._cap(10, 0, 0) is None


def test_draft_and_plan_routes(client, db, storage, monkeypatch) -> None:
    studio = _Studio()
    _use(monkeypatch, {})
    pid = _locked(db)
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    monkeypatch.delenv(render_client.RENDER_URL_ENV, raising=False)
    draft, plan = (f"/internal/productions/{pid}/{name}" for name in ("draft", "fix-plan"))
    assert client.post(draft, json={}).status_code == 503
    monkeypatch.setattr(render_client, "default_client", lambda: studio)
    assert client.post(draft, json={}).status_code == 409
    assert client.post("/internal/productions/missing/draft", json={}).status_code == 404
    assert client.post("/internal/productions/missing/fix-plan", json={}).status_code == 404
    _film(pid)
    assert len(client.post(draft, json={}).json()["parts"]) == 4
    assert client.post(plan, json={}).json()["shots"] == []

    async def broken(_payload):
        raise render_client.RenderFailed("no space")

    studio.render = broken
    storage_assets.record_asset(
        None, pid, kind="music", uri="s3://studio/m.mp3", role="score", cost_usd=0
    )
    storage["m.mp3"] = b"music"
    assert client.post(draft, json={}).status_code == 502
    monkeypatch.setattr(
        gen, "registry_for", lambda _vault: (_ for _ in ()).throw(gen.ProviderMissing("no key"))
    )
    assert client.post(plan, json={}).status_code == 503


# ---------------------------------------------------------------------------
# One clip first
# ---------------------------------------------------------------------------


class _Measured(_Studio):
    def __init__(self, width: int, height: int):
        super().__init__()
        self.size = {"width": width, "height": height}

    async def keyframes(self, payload):
        return {"frames": [], "measurements": self.size}


def test_the_first_clip_is_filmed_and_measured_alone(db, storage, monkeypatch) -> None:
    _use(monkeypatch, {})
    monkeypatch.setattr(render_client, "default_client", lambda: _Measured(1920, 1080))
    pid = _locked(db)
    provider = _Provider()
    registry = _registry(provider)
    run = studio_qc.studio_shoot.run_shoot
    report = asyncio.run(run(None, pid, {}, registry=registry))
    assert report["status"] == "needs_decision" and report["takes"] == 1
    assert "came back wide but the film is upright" in report["decisions"][0]["reason"]
    status = [s["status"] for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]]
    assert status == ["rejected", "planned", "planned", "planned"]
    monkeypatch.setattr(render_client, "default_client", lambda: _Measured(1080, 1920))
    again = asyncio.run(run(None, pid, {}, registry=registry, retry_rejected=True))
    assert again["status"] == "complete" and again["shots_generated"] == 4


def test_an_unmeasured_first_clip_does_not_hold_the_others(db, storage, monkeypatch) -> None:
    _use(monkeypatch, {})
    monkeypatch.setattr(render_client, "default_client", lambda: _Measured(0, 0))
    pid = _locked(db)
    running, most, lock = [], [0, 0], threading.Lock()
    provider = _Provider()
    generate = provider.generate

    async def watched(request):
        if request.kind.value != "video":
            return await generate(request)
        with lock:
            most[1] += 1
            first = most[1] == 1
            running.append(request)
            most[0] = max(most[0], len(running))
        await asyncio.sleep(0.05)
        assert not first or most[1] == 1  # nothing else was ordered meanwhile
        running.remove(request)
        return await generate(request)

    provider.generate = watched
    _film(pid, provider)
    assert most[0] > 1


# ---------------------------------------------------------------------------
# The first price
# ---------------------------------------------------------------------------


def test_the_first_price_counts_the_shots_a_short_film_really_has() -> None:
    rates = cost.Rates(video_per_second=0.1, retake_factor=1.0)
    first = cost.estimate_from_runtime(15, rates)
    # Shots of three seconds, each with the half second that is cut away.
    assert first.shots == 5 and first.lines["video"] == 1.75
    counts = [cost.estimate_from_runtime(s, rates).shots for s in (30, 60, 90, 180)]
    assert counts == [10, 13, 15, 30]


# ---------------------------------------------------------------------------
# Any agent can watch
# ---------------------------------------------------------------------------


def _ask_director(pid: str):
    async def ask():
        with activity.for_production(pid):
            return await intake._call_json(
                "STUDIO-02-DIRECTOR", "Read the notes.", "studio change plan"
            )

    return asyncio.run(ask())


def test_an_agent_watches_a_clip_when_its_job_needs_it(db, storage, monkeypatch) -> None:
    studio = _Studio()
    monkeypatch.setattr(render_client, "default_client", lambda: studio)
    models = _use(monkeypatch, {"STUDIO-02-DIRECTOR": [{"watch": ["s1", "nope"]}, {"items": []}]})
    pid = _locked(db)
    assert _ask_director(pid)[0] == {"watch": ["s1", "nope"]}  # nothing was filmed or offered
    assert "You can watch" not in models.prompts("STUDIO-02-DIRECTOR")[0]
    _film(pid)
    asyncio.run(studio_dailies.make_draft(None, pid, client=studio))
    models.calls.clear()
    assert _ask_director(pid)[0] == {"items": []}
    first, second = models.prompts("STUDIO-02-DIRECTOR")
    assert "You can watch" in first and "draft, " in first and "[data:" not in first
    assert "s1 at 1.0s: [data:image/jpeg;base64,AAAA]" in second and "You can watch" not in second
    assert second.endswith("Read the notes.")


def test_a_video_that_cannot_be_shown_does_not_stop_the_agent(db, storage, monkeypatch) -> None:
    studio = _Studio()
    monkeypatch.setattr(render_client, "default_client", lambda: studio)
    models = _use(monkeypatch, {"STUDIO-02-DIRECTOR": [{"watch": ["s1"]}, {"items": []}]})
    pid = _locked(db)
    _film(pid)
    storage.clear()
    models.calls.clear()
    assert _ask_director(pid)[0] == {"items": []}
    assert "s1 could not be read" in models.prompts("STUDIO-02-DIRECTOR")[1]
    models.calls.clear()
    models.answers["STUDIO-02-DIRECTOR"] = {"items": []}
    assert _ask_director(pid)[0] == {"items": []}
    assert len(models.prompts("STUDIO-02-DIRECTOR")) == 1  # one call when nobody asks

    def lost(*_args, **_kwargs):
        raise OSError("down")

    monkeypatch.setattr(viewing.storage_assets, "list_assets", lost)
    assert _ask_director(pid)[0] == {"items": []}


def test_only_videos_that_exist_are_shown_and_not_too_many() -> None:
    videos = viewing.Videos({f"s{n}": {} for n in range(6)})
    assert videos.asked({"watch": ["s1", "s1", "x", "s2", "s3", "s4", "s5"]}) == [
        "s1",
        "s2",
        "s3",
        "s4",
    ]
    for answer in (None, {"watch": "s1"}, {"watch": ["s1"], "items": []}, {"items": []}):
        assert videos.asked(answer) == []
    long = {"asset_id": "a", "uri": "s3://b/a", "metadata": {"bytes": 10**12}}
    assert "too long" in asyncio.run(viewing._frames("film", long, False))[0]
