"""theStudio build-out PR 6: spend reservations, the monthly cap and the shot engine."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

mp = importlib.import_module("orchestrator.studio.media_providers")
shoot_plan = importlib.import_module("orchestrator.studio.shoot")
brief_mod = importlib.import_module("orchestrator.studio.brief")
spend = importlib.import_module("orchestrator.storage_spend")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_takes = importlib.import_module("orchestrator.storage_takes")
storage_shots = importlib.import_module("orchestrator.storage_shots")
engine = importlib.import_module("orchestrator.studio_shoot")
references = importlib.import_module("orchestrator.studio_references")
take_runner = importlib.import_module("orchestrator.studio_takes")
gen = importlib.import_module("orchestrator.studio_generation")
llm = importlib.import_module("orchestrator.llm_delegation")
edit = importlib.import_module("orchestrator.studio.edit")
object_store = importlib.import_module("orchestrator.object_store")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401

BRIEF = {
    **GOOD_BRIEF,
    "characters": [
        {"name": "Pip", "description": "a folded paper boat"},
        {"name": "Mara", "description": "a girl in a yellow raincoat"},
    ],
    "locations": ["flooded street", "workshop"],
    "platforms": ["tiktok"],
}


def _plan(shots: int = 4) -> list[dict]:
    return [
        {
            "title": "One",
            "shots": [
                {
                    "id": f"s{i}",
                    "description": f"Pip shot {i}",
                    "duration_s": 90 / shots,
                    "style": "animation",
                    "characters": ["Pip"] if i % 2 else ["Pip", "Mara"],
                    "location": "flooded street" if i < 2 else "workshop",
                    "camera": "low angle",
                    "dialogue": "Home." if i == 0 else "",
                }
                for i in range(shots)
            ],
        }
    ]


def _brief():
    return brief_mod.normalize_brief({"title": "Paper Boat", **BRIEF})[0]


# ---------------------------------------------------------------------------
# Pure planning
# ---------------------------------------------------------------------------


def test_reference_jobs_cover_each_subject_once() -> None:
    plan = [{"shots": [{**s, "status": "planned"} for s in _plan()[0]["shots"]]}]
    jobs = shoot_plan.reference_jobs(_brief(), plan)
    assert [j.subject for j in jobs] == [
        "character:pip",
        "character:mara",
        "location:flooded-street",
        "location:workshop",
    ]
    assert jobs[0].role == "character_ref" and jobs[2].role == "location_ref"
    assert "a folded paper boat" in jobs[0].prompt and "no people" in jobs[2].prompt
    stranger = shoot_plan.reference_jobs(_brief(), [{"shots": [{"characters": ["Zed", " "]}]}])
    assert [j.name for j in stranger] == ["Zed"]


def test_shot_prompt_and_references() -> None:
    shot = _plan()[0]["shots"][0]
    prompt = shoot_plan.shot_prompt(shot, _brief())
    assert prompt.startswith("Pip shot 0. Camera: low angle")
    assert "Pip (a folded paper boat)" in prompt and 'Dialogue: "Home."' in prompt
    assert "Look: animation style" in prompt
    refs = {"character:pip": {"asset_id": "a"}, "location:flooded-street": {"asset_id": "b"}}
    assert [r["asset_id"] for r in shoot_plan.shot_references(shot, refs)] == ["a", "b"]
    assert (
        shoot_plan.shot_prompt({"description": "x", "characters": ["Zed"]}, _brief()).count("Zed")
        == 1
    )


def test_pending_shots_and_status() -> None:
    plan = [{"shots": [{"status": "planned"}, {"status": "generating"}, {"status": "generated"}]}]
    assert len(shoot_plan.shots_to_generate(plan)) == 2
    report = shoot_plan.ShootReport()
    assert shoot_plan.final_status(report, 0) == "complete"
    assert shoot_plan.final_status(report, 2) == "partial"
    report.decisions.append({"shot_id": "s1"})
    assert shoot_plan.final_status(report, 0) == "needs_decision"
    report.stop_reason = "cap"
    assert shoot_plan.final_status(report, 0) == "stopped_at_cap"
    assert report.to_dict()["stop_reason"] == "cap"


# ---------------------------------------------------------------------------
# Spend reservations against real PostgreSQL
# ---------------------------------------------------------------------------


def _locked(db, cap: float = 40.0, **overrides) -> str:
    prod = sp.create_production(
        None, title="Paper Boat", brief=dict(BRIEF), target_runtime_s=90.0, **overrides
    )
    pid = prod["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=min(10, cap), cost_cap_usd=cap)
    storage_shots.replace_shot_plan(None, pid, _plan())
    return pid


def test_reservations_hold_the_production_cap(db, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(db, cap=10)
    first = spend.reserve(None, pid, 6)
    with pytest.raises(spend.SpendRefused) as info:
        spend.reserve(None, pid, 5)
    assert info.value.scope == "production" and "reserved" in str(info.value)
    assert spend.release(None, first["reservation_id"])
    assert not spend.release(None, first["reservation_id"])
    second = spend.reserve(None, pid, 5)
    asset = storage_assets.record_asset(
        None,
        pid,
        kind="image",
        uri="dryrun://image/a.png",
        cost_usd=5.5,
        reservation_id=second["reservation_id"],
    )
    assert asset["cost_usd"] == 5.5
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(5.5)
    with pytest.raises(sp.pr.ProductionError):
        storage_assets.record_asset(
            None,
            pid,
            kind="image",
            uri="dryrun://image/b.png",
            cost_usd=1,
            reservation_id=second["reservation_id"],
        )
    summary = spend.spend_summary(None)
    assert summary["settled_usd"] == pytest.approx(5.5) and summary["open_jobs"] == 0
    assert summary["monthly_cap_usd"] is None and summary["remaining_usd"] is None


def test_monthly_cap_spans_productions(db, monkeypatch) -> None:
    monkeypatch.setenv(spend.MONTHLY_CAP_ENV, "8")
    one, two = _locked(db), _locked(db)
    spend.reserve(None, one, 5)
    with pytest.raises(spend.SpendRefused) as info:
        spend.reserve(None, two, 4)
    assert info.value.scope == "monthly"
    assert spend.reserve(None, two, 4, cap_usd=100)["status"] == "reserved"
    summary = spend.spend_summary(None)
    assert summary["reserved_usd"] == pytest.approx(9) and summary["remaining_usd"] == 0


def test_reserve_guards(db, monkeypatch) -> None:
    with pytest.raises(LookupError):
        spend.reserve(None, "missing", 1)
    draft = sp.create_production(None, title="Draft")["production_id"]
    with pytest.raises(sp.pr.ProductionError):
        spend.reserve(None, draft, 1)
    for raw, expected in (
        ("", None),
        # A cap that is not an amount stops spending instead of lifting the limit.
        ("abc", 0.0),
        ("-1", 0.0),
        ("nan", 0.0),
        ("12.5", 12.5),
        ("$1,500", 1500.0),
    ):
        monkeypatch.setenv(spend.MONTHLY_CAP_ENV, raw)
        assert spend.monthly_cap() == expected
    assert len(spend.current_period()) == 7


def test_set_shot_status(db) -> None:
    pid = _locked(db)
    storage_shots.set_shot_status(None, pid, "s0", "generated")
    assert storage_shots.get_shot_plan(None, pid)[0]["shots"][0]["status"] == "generated"
    with pytest.raises(sp.pr.ProductionError):
        storage_shots.set_shot_status(None, pid, "s0", "weird")
    with pytest.raises(LookupError):
        storage_shots.set_shot_status(None, pid, "nope", "generated")


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------


class _Provider:
    """Generates placeholder bytes; can fail or refuse on chosen prompts."""

    name = "gemini"
    model = "test"
    kinds = frozenset(mp.MediaKind)

    def __init__(self, *, fail_once=(), always_fail=(), refuse=(), reject=(), cost=0.5):
        self.reject = set(reject)
        self.fail_once = set(fail_once)
        self.always_fail = set(always_fail)
        self.refuse = set(refuse)
        self.cost = cost
        self.requests: list = []

    def estimate_cost(self, _request) -> float:
        return self.cost

    async def generate(self, request):
        self.requests.append(request)
        for marker in list(self.fail_once):
            if marker in request.prompt:
                self.fail_once.discard(marker)
                raise mp.ProviderError("transient")
        if any(m in request.prompt for m in self.always_fail):
            raise mp.ProviderError("broken")
        if request.kind is mp.MediaKind.VIDEO and any(m in request.prompt for m in self.reject):
            raise mp.ProviderRejected("Gemini answered 400: wrong field")
        if any(m in request.prompt for m in self.refuse):
            raise mp.ProviderRefusal("blocked by safety")
        mime = "image/png" if request.kind is mp.MediaKind.IMAGE else "video/mp4"
        return mp.MediaResult(
            request.kind,
            "gemini",
            "test",
            "",
            request.duration_s,
            self.cost,
            metadata={"aspect_ratio": request.aspect_ratio},
            content=b"bytes-" + request.prompt[:8].encode(),
            mime_type=mime,
        )


def _registry(provider):
    registry = mp.MediaProviderRegistry()
    registry.register(provider)
    return registry


@pytest.fixture
def storage(monkeypatch):
    stored: dict[str, bytes] = {}

    def put(settings, key, body, content_type, metadata):
        stored[key] = body
        return {"bucket": "studio", "key": key, "etag": "e", "url": "u"}

    monkeypatch.setattr(object_store, "put_object", put)
    monkeypatch.setattr(object_store, "get_object", lambda settings, key: stored.get(key))
    monkeypatch.setattr(
        object_store,
        "open_object",
        lambda settings, key, byte_range=None: (
            object_store.OpenObject(iter([stored[key]]), len(stored[key]), None)
            if key in stored
            else None
        ),
    )
    return stored


@pytest.fixture
def legal_clear(monkeypatch):
    async def fake(**kwargs):
        if kwargs["agent_id"] == "STUDIO-14-DP":
            return None, "gemini", "g", "r"  # no rewrite: refusals escalate
        return {"flags": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)


def _shoot(pid, provider, **kwargs):
    return asyncio.run(engine.run_shoot(None, pid, {}, registry=_registry(provider), **kwargs))


def test_shoot_makes_references_then_clips(db, storage, legal_clear) -> None:
    pid = _locked(db)
    provider = _Provider(fail_once=["Pip shot 2"])
    report = _shoot(pid, provider)
    assert report["status"] == "complete", report
    assert report["references_made"] == 4 and report["shots_generated"] == 4
    assert report["takes"] == 5 and report["failures"][0]["shot_id"] == "s2"
    videos = [r for r in provider.requests if r.kind is mp.MediaKind.VIDEO]
    assert all(r.aspect_ratio == "9:16" for r in videos)
    assert all(len(r.options["reference_images"]) >= 2 for r in videos)
    production = sp.get_production(None, pid)
    assert production["status"] == "in_production"
    assert production["cost_actual_usd"] == pytest.approx(4 * 0.5 + 4 * 0.5)
    assert production["metadata"]["shoot"]["status"] == "complete"
    plan = storage_shots.get_shot_plan(None, pid)
    assert {s["status"] for s in plan[0]["shots"]} == {"generated"}
    takes = storage_takes.list_takes(None, pid, "s2")
    assert [t["status"] for t in takes] == ["failed", "succeeded"] and takes[1]["asset_id"]
    assert spend.spend_summary(None)["open_jobs"] == 0
    # A second run finds the references and has nothing left to shoot.
    again = _shoot(pid, _Provider())
    assert again["references_existing"] == 4 and again["shots_generated"] == 0


def test_shoot_stops_at_the_cap(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(db, cap=3.45)  # Legal's calls hold a little of it too
    report = _shoot(pid, _Provider(cost=0.5), max_parallel=1)
    assert report["status"] == "stopped_at_cap" and "cap" in report["stop_reason"]
    assert report["references_made"] == 4 and report["shots_generated"] == 2
    production = sp.get_production(None, pid)
    assert production["cost_actual_usd"] <= 3.45
    statuses = [s["status"] for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]]
    assert statuses.count("generated") == 2 and statuses.count("planned") == 2


def test_shoot_stops_in_references_at_the_cap(db, storage, legal_clear) -> None:
    pid = _locked(db, cap=1.0)
    report = _shoot(pid, _Provider(cost=0.5))
    assert report["status"] == "stopped_at_cap" and report["shots_generated"] == 0


@pytest.mark.parametrize(
    ("platforms", "aspect"),
    [
        (["TikTok", "Instagram Reels", "YouTube Shorts"], "9:16"),  # as the Producer stores them
        (["YouTube", "TikTok"], "9:16"),
        (["youtube_shorts"], "9:16"),
        (["YouTube", "Facebook video"], "16:9"),
        (["Film master"], "16:9"),
    ],
)
def test_the_shape_of_the_clips_is_one_the_render_needs(platforms, aspect) -> None:
    production = {"title": "Paper Boat", "brief": {**BRIEF, "platforms": platforms}}
    assert shoot_plan.aspect_ratio(production) == aspect
    assert aspect in {spec.aspect_ratio for spec in edit.masters_for(platforms)}
    assert not [i for i in brief_mod.normalize_brief(production["brief"])[1] if "platform" in i]


def test_clips_of_the_wrong_shape_are_filmed_again_before_the_first_cut(
    db, storage, legal_clear, monkeypatch
) -> None:
    pid = _locked(db)
    with monkeypatch.context() as before:
        before.setattr(shoot_plan, "aspect_ratio", lambda _production: "16:9")
        assert _shoot(pid, _Provider())["shots_generated"] == 4
    provider = _Provider()
    report = _shoot(pid, provider)
    assert report["status"] == "complete" and report["shots_generated"] == 4
    assert [r.aspect_ratio for r in provider.requests] == ["9:16"] * 4  # and no new references
    assert _shoot(pid, provider)["shots_generated"] == 0 and _clips_ordered(provider) == 4


def test_a_film_that_was_cut_keeps_its_clips() -> None:
    plan = [{"shots": [{"id": "s0", "status": "generated"}]}]
    clip = {
        "kind": "video",
        "role": "clip",
        "shot_id": "s0",
        "metadata": {"provider_metadata": {"aspect_ratio": "16:9"}},
    }
    assert len(shoot_plan.wrong_shape(plan, [clip], "9:16")) == 1
    assert shoot_plan.wrong_shape(plan, [clip, {"kind": "master"}], "9:16") == []


def test_a_long_style_guide_does_not_push_out_the_fix_and_the_sound() -> None:
    brief = _brief()
    brief.tone, brief.look = "dramatic music", "x" * 5000
    shot = {"description": "Pip sails", "metadata": {"qc_feedback": "make the hull black"}}
    prompt = shoot_plan.shot_prompt(shot, brief)
    assert len(prompt) == 4000 and "make the hull black" in prompt
    assert "No music" in prompt and prompt.index("No music") < prompt.index("dramatic music")


def _clips_ordered(provider) -> int:
    return len([r for r in provider.requests if r.kind is mp.MediaKind.VIDEO])


def test_shoot_ends_when_the_provider_accepts_no_order(db, storage, legal_clear) -> None:
    pid = _locked(db)
    provider = _Provider(reject=["Pip shot"])
    report = _shoot(pid, provider, max_parallel=1)
    assert report["status"] == "refused" and "wrong field" in report["refusal"]
    assert _clips_ordered(provider) == 1 and report["shots_skipped"] == 3
    statuses = [s["status"] for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]]
    assert statuses == ["planned"] * 4
    # Once orders are accepted again, the same shoot goes on.
    assert _shoot(pid, _Provider())["status"] == "complete"


def test_one_order_that_is_not_accepted_does_not_end_the_shoot(db, storage, legal_clear) -> None:
    pid = _locked(db)
    provider = _Provider(reject=["Pip shot 2"])
    report = _shoot(pid, provider, max_parallel=1)
    assert report["status"] == "partial" and report["shots_generated"] == 3
    assert _clips_ordered(provider) == 4  # the same order is not sent twice


def test_shoot_failures_and_decisions(db, storage, legal_clear) -> None:
    pid = _locked(db)
    provider = _Provider(
        always_fail=["Pip shot 1", "plate of workshop"], refuse=["Pip shot 3", "Mara, a girl"]
    )
    held = _shoot(pid, provider)
    # Neither a refused nor a failed reference may be left out without asking.
    assert held["status"] == "needs_decision" and held["shots_generated"] == 0
    assert {d["reference"] for d in held["decisions"] if d["missing"]} == {
        "character:mara",
        "location:workshop",
    }
    failed = [f for f in held["failures"] if f["reference"] == "location:workshop"]
    assert [f["attempt"] for f in failed] == [1, 2]
    assert not [r for r in provider.requests if r.kind is mp.MediaKind.VIDEO]

    # A person films without them. The choice holds for later runs of the same production.
    report = _shoot(pid, provider, film_without=["character:mara", "location:workshop"])
    assert report["status"] == "needs_decision"
    assert {d.get("shot_id") for d in report["decisions"]} == {"s3"}
    assert len([f for f in report["failures"] if f.get("shot_id") == "s1"]) == 2
    images = len([r for r in provider.requests if r.kind is mp.MediaKind.IMAGE])
    _shoot(pid, provider)
    assert len([r for r in provider.requests if r.kind is mp.MediaKind.IMAGE]) == images
    statuses = {s["id"]: s["status"] for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]}
    assert statuses == {"s0": "generated", "s1": "planned", "s2": "generated", "s3": "rejected"}


def test_a_reference_that_fails_once_is_made_again(db, storage, legal_clear) -> None:
    pid = _locked(db)
    provider = _Provider(fail_once=["Mara, a girl"])
    report = _shoot(pid, provider)
    assert report["status"] == "complete" and report["references_made"] == 4
    assert not report["decisions"] and report["failures"][0]["reference"] == "character:mara"
    videos = [r for r in provider.requests if r.kind is mp.MediaKind.VIDEO]
    assert sorted(len(r.options["reference_images"]) for r in videos) == [2, 2, 3, 3]


def test_redoing_a_reference_ends_filming_without_it(db, storage, legal_clear) -> None:
    pid = _locked(db)
    _shoot(pid, _Provider(always_fail=["Mara, a girl"]))
    redone = _shoot(pid, _Provider(), redo_references=["character:mara"])
    assert redone["status"] == "complete" and redone["references_made"] == 1
    assert "filmed_without" not in sp.get_production(None, pid)["metadata"]
    _shoot(pid, _Provider(), film_without=["character:mara"])
    assert sp.get_production(None, pid)["metadata"]["filmed_without"] == ["character:mara"]
    _shoot(pid, _Provider(), redo_references=["character:mara"])
    assert sp.get_production(None, pid)["metadata"]["filmed_without"] == []


def test_no_shot_is_filmed_when_a_stored_reference_does_not_load(
    db, storage, legal_clear, monkeypatch
) -> None:
    pid = _locked(db)
    _shoot(pid, _Provider(always_fail=["Pip shot"]))
    pictures = dict(storage)
    storage.clear()
    provider = _Provider()
    gone = _shoot(pid, provider)
    assert gone["status"] == "needs_decision" and not provider.requests
    assert all(d["missing"] and d["remake"] for d in gone["decisions"])

    def down(settings, key):
        raise RuntimeError("down")

    with monkeypatch.context() as patch:
        patch.setattr(object_store, "get_object", down)
        waiting = _shoot(pid, provider)
    assert not provider.requests and not any(d["remake"] for d in waiting["decisions"])
    storage.update(pictures)
    assert _shoot(pid, provider)["status"] == "complete"


def test_shoot_guards(db, legal_clear) -> None:
    with pytest.raises(LookupError):
        _shoot("missing", _Provider())
    draft = sp.create_production(None, title="Draft")["production_id"]
    with pytest.raises(sp.pr.ProductionError):
        _shoot(draft, _Provider())
    pid = sp.create_production(None, title="P", brief=dict(BRIEF))["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=1, cost_cap_usd=5)
    with pytest.raises(sp.pr.ProductionError):
        _shoot(pid, _Provider())


def test_reference_images_skip_unreadable(monkeypatch) -> None:
    def boom(settings, key):
        raise RuntimeError("down")

    monkeypatch.setattr(object_store, "get_object", boom)
    assets = [{"uri": "s3://b/k.png"}, {"uri": "dryrun://image/x.png"}, {"uri": "s3://b"}]
    assert references.reference_images(None, assets) == []


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


def _locked_via_api(client, monkeypatch, cap=40) -> str:
    pid = client.post("/internal/productions", json={"title": "Paper Boat", "brief": BRIEF}).json()[
        "production_id"
    ]

    async def fake(**kwargs):
        answers = {
            "STUDIO-03-HEAD-WRITER": {"scenes": _plan(12)},
            "STUDIO-04-SCRIPT-EDITOR": {"approved": True},
        }
        return answers.get(kwargs["agent_id"], {"flags": []}), "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    client.post(f"/internal/productions/{pid}/rights-review", json={})
    assert (
        client.post(
            f"/internal/productions/{pid}/lock-brief", json={"cost_cap_usd": cap}
        ).status_code
        == 200
    )
    return pid


def test_shoot_routes(client, db, storage, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    assert client.post("/internal/productions/missing/shoot", json={}).status_code == 404
    pid = _locked_via_api(client, monkeypatch)
    no_plan = client.post(f"/internal/productions/{pid}/shoot", json={"wait": True})
    assert no_plan.status_code == 409
    assert client.post(f"/internal/productions/{pid}/script", json={}).json()["status"] == "ready"
    done = client.post(f"/internal/productions/{pid}/shoot", json={"wait": True})
    assert done.status_code == 202 and done.json()["status"] == "complete", done.text
    status = client.get(f"/internal/productions/{pid}/shoot").json()
    assert status["running"] is False and status["shots_generated"] == 12
    assert client.get("/internal/productions/missing/shoot").status_code == 404
    started = client.post(f"/internal/productions/{pid}/shoot", json={}).json()
    assert started["running"] is True
    assert client.get("/internal/studio/spend").json()["open_jobs"] >= 0
    assert client.get("/internal/studio/spend?period=2026-12").status_code == 200
    assert client.get("/internal/studio/spend?period=bad").status_code == 422


def test_shoot_route_without_provider(client, db, monkeypatch) -> None:
    monkeypatch.delenv("STUDIO_MEDIA_PROVIDER", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    pid = _locked_via_api(client, monkeypatch)
    assert client.post(f"/internal/productions/{pid}/shoot", json={}).status_code == 503


def test_generate_route_reports_the_cap_scope(client, db, storage, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    pid = _locked_via_api(client, monkeypatch)
    monkeypatch.setenv(spend.MONTHLY_CAP_ENV, "0")
    monkeypatch.setattr(gen, "registry_for", lambda _v: _registry(_Provider(cost=1)))
    out = client.post(
        f"/internal/productions/{pid}/generate", json={"kind": "image", "prompt": "boat"}
    )
    assert out.status_code == 409 and out.json()["detail"]["scope"] == "monthly"


# ---------------------------------------------------------------------------
# Build-out PR 11: two video models, routing, comparison and failover
# ---------------------------------------------------------------------------


class _Grok(_Provider):
    name = "xai"
    model = "grok-test"
    kinds = frozenset({mp.MediaKind.VIDEO})

    async def generate(self, request):
        result = await super().generate(request)
        return mp.MediaResult(
            result.kind,
            "xai",
            "grok-test",
            "",
            result.duration_s,
            result.cost_usd,
            content=result.content,
            mime_type="video/mp4",
        )


def _two(gemini, grok):
    registry = _registry(gemini)
    registry.register(grok)
    return registry


def _shoot_two(pid, gemini, grok, **kwargs):
    return asyncio.run(engine.run_shoot(None, pid, {}, registry=_two(gemini, grok), **kwargs))


def test_shoot_routes_by_type_and_compares_models(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.setenv(take_runner.COMPARE_ENV, "all")
    monkeypatch.delenv(take_runner.ROUTES_ENV, raising=False)
    pid = _locked(db)
    gemini, grok = _Provider(), _Grok()
    report = _shoot_two(pid, gemini, grok)
    assert report["status"] == "complete", report
    assert report["shots_generated"] == 4 and report["shots_compared"] == 4
    assert report["takes_by_provider"] == {"gemini": 4, "xai": 4}
    shots = {s["id"]: s for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]}
    # s0 has dialogue, so Veo leads; the animation shots lead on Grok Imagine.
    assert shots["s0"]["metadata"]["route"]["provider"] == "gemini"
    assert shots["s1"]["metadata"]["route"]["provider"] == "xai"
    assert shots["s1"]["metadata"]["route"]["alternate"] == "gemini"
    takes = storage_takes.list_takes(None, pid, "s1")
    assert [t["provider"] for t in takes] == ["xai", "gemini"]
    assert all(t["metadata"]["compared"] for t in takes)
    assert all(r.provider == "xai" for r in grok.requests)


def test_shoot_fails_over_to_the_other_model(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.setenv(take_runner.COMPARE_ENV, "off")
    monkeypatch.setenv(take_runner.ROUTES_ENV, "animation=xai")
    pid = _locked(db)
    report = _shoot_two(pid, _Provider(), _Grok(always_fail=["Pip shot 2"]))
    assert report["status"] == "complete", report
    assert report["shots_compared"] == 0
    assert {f["provider"] for f in report["failures"]} == {"xai"}
    takes = storage_takes.list_takes(None, pid, "s2")
    assert takes[-1]["provider"] == "gemini" and takes[-1]["status"] == "succeeded"


def test_shoot_leaves_a_model_that_accepts_no_order(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.setenv(take_runner.COMPARE_ENV, "off")
    monkeypatch.setenv(take_runner.ROUTES_ENV, "animation=xai")
    pid = _locked(db)
    grok = _Grok(reject=["Pip shot"])
    report = _shoot_two(pid, _Provider(), grok, max_parallel=1)
    assert report["status"] == "complete" and not report["refusal"]
    assert _clips_ordered(grok) == 1


def test_a_refusing_alternate_is_only_a_loss(db, storage, legal_clear, monkeypatch) -> None:
    monkeypatch.setenv(take_runner.COMPARE_ENV, "all")
    pid = _locked(db)
    report = _shoot_two(pid, _Provider(refuse=["Pip shot 1"]), _Grok())
    assert report["status"] == "complete", report
    assert report["decisions"] == []
    assert any("alternate refused" in f["error"] for f in report["failures"])
    statuses = {s["id"]: s["status"] for s in storage_shots.get_shot_plan(None, pid)[0]["shots"]}
    assert statuses["s1"] == "generated"


def test_route_for_shot_keeps_the_comparison_winner(monkeypatch) -> None:
    shot = {
        "id": "s1",
        "style": "animation",
        "duration_s": 4,
        "metadata": {"model_comparison": {"winner_provider": "gemini"}},
    }
    kept = take_runner.route_for_shot(shot, ["gemini", "xai"], routes={}, compare=True)
    assert kept.provider == "gemini" and kept.alternate == "" and "won" in kept.reason
    lost = take_runner.route_for_shot(shot, ["xai"], routes={"animation": "xai"}, compare=True)
    assert lost.provider == "xai"
    monkeypatch.setenv(take_runner.COMPARE_ENV, "sample")
    assert take_runner.comparison_mode({"metadata": {}}) == "sample"
    assert take_runner.comparison_mode({"metadata": {"compare_models": "all"}}) == "all"


def test_a_long_comic_leaves_room_for_the_fix_and_the_look() -> None:
    brief = _brief()
    brief.look = "ink and paper " + "x" * 200
    panels = [f"{n} " + "the boat drifts on and the lantern swings " * 6 for n in range(12)]
    meta = {"panels": panels, "qc_feedback": "make the hull black", "sound_notes": "rain " * 50}
    shot = {"description": "Pip sails " * 60, "metadata": {**meta, "flow": {"opens": "Pip waits"}}}
    prompt = shoot_plan.shot_prompt(shot, brief)
    assert len(prompt) <= shoot_plan.MAX_PROMPT_CHARS and "make the hull black" in prompt
    assert "ink and paper" in prompt and "Last: 11 the boat" in prompt
    assert "Pip waits" not in prompt  # the first panel shows it
    short = {**shot, "metadata": {**meta, "panels": ["Pip waits", "Pip sails", "Pip lands"]}}
    assert "First: Pip waits. Then: Pip sails. Last: Pip lands" in shoot_plan.shot_prompt(
        short, brief
    )
