"""Regressions from the December 2026 error sweep: each test names the fault it guards."""

from __future__ import annotations

import asyncio
import importlib
import sys
import wave
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "services" / "api-gateway"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

mp = importlib.import_module("orchestrator.studio.media_providers")
producer = importlib.import_module("orchestrator.studio.producer")
sp = importlib.import_module("orchestrator.storage_productions")
storage_takes = importlib.import_module("orchestrator.storage_takes")
storage_shots = importlib.import_module("orchestrator.storage_shots")
engine = importlib.import_module("orchestrator.studio_shoot")
studio_qc = importlib.import_module("orchestrator.studio_qc")
gen = importlib.import_module("orchestrator.studio_generation")
object_store = importlib.import_module("orchestrator.object_store")
llm = importlib.import_module("orchestrator.llm_delegation")
transport = importlib.import_module("orchestrator.llm_delegation.transport")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401
from test_studio_qc import GOOD, _redo, _Studio
from test_studio_shoot import (  # noqa: F401
    _locked,
    _Provider,
    _registry,
    _shoot,
    legal_clear,
    storage,
)


def _shots(pid: str) -> dict[str, dict]:
    return {s["id"]: s for scene in storage_shots.get_shot_plan(None, pid) for s in scene["shots"]}


# --- Shoot -----------------------------------------------------------------


def test_a_rejected_shot_can_be_filmed_again(db, storage, legal_clear) -> None:
    pid = _locked(db)
    assert _shoot(pid, _Provider(refuse=["Pip shot 3"]))["status"] == "needs_decision"
    assert _shots(pid)["s3"]["status"] == "rejected"
    assert _shoot(pid, _Provider())["shots_generated"] == 0  # QC's own redos leave it alone
    again = _shoot(pid, _Provider(), retry_rejected=True)
    assert again["status"] == "complete" and again["shots_generated"] == 1


def test_an_unexpected_error_stops_the_shoot_cleanly(db, storage, legal_clear, monkeypatch) -> None:
    pid = _locked(db)
    real = storage_takes.update_take

    def update_take(settings, production_id, take_id, **kwargs):
        if kwargs.get("status") == "succeeded":
            raise RuntimeError("database went away")
        return real(settings, production_id, take_id, **kwargs)

    monkeypatch.setattr(storage_takes, "update_take", update_take)
    provider = _Provider()
    report = _shoot(pid, provider, max_parallel=1)
    videos = [r for r in provider.requests if r.kind is mp.MediaKind.VIDEO]
    assert len(videos) == 1 and report["shots_generated"] == 0
    assert "database went away" in report["failures"][-1]["error"]


def test_a_storage_failure_is_not_paid_for_twice(db, storage, legal_clear, monkeypatch) -> None:
    pid = _locked(db)
    assert _shoot(pid, _Provider(always_fail=["Pip shot"]))["references_made"] == 4

    def down(*_args, **_kwargs):
        raise RuntimeError("no space")

    monkeypatch.setattr(object_store, "put_object", down)
    provider = _Provider()
    report = _shoot(pid, provider, max_parallel=1)
    assert len(provider.requests) == 1 and report["shots_generated"] == 0


def test_a_malformed_provider_answer_is_charged_as_an_estimate() -> None:
    class Broken(_Provider):
        async def generate(self, request):
            raise KeyError("uri")

    registry = _registry(Broken(cost=0.7))
    request = mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="boat", duration_s=4)
    with pytest.raises(mp.ProviderCharged) as info:
        asyncio.run(registry.generate(request))
    assert info.value.cost_usd == pytest.approx(0.7)


def test_a_cut_off_voice_file_is_charged_as_an_estimate() -> None:
    class Broken(_Provider):
        async def generate(self, request):
            raise wave.Error("not a WAVE file")

    request = mp.MediaRequest(kind=mp.MediaKind.VOICE, prompt="Hello")
    with pytest.raises(mp.ProviderCharged):
        asyncio.run(_registry(Broken(cost=0.1)).generate(request))


def test_a_clip_that_may_be_paid_is_not_ordered_again(db, storage, legal_clear) -> None:
    class Lost(_Provider):
        async def generate(self, request):
            result = await super().generate(request)
            if request.kind is mp.MediaKind.VIDEO and "Pip shot 1" in request.prompt:
                raise mp.ProviderCharged("no answer", cost_usd=self.cost)
            return result

    pid = _locked(db)
    provider = Lost()
    report = _shoot(pid, provider)
    asked = [r for r in provider.requests if "Pip shot 1" in r.prompt]
    assert len(asked) == 1 and report["status"] == "needs_decision"
    assert "films it again" in report["decisions"][0]["reason"]
    # The lost clip counts toward the spending caps like the others.
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(
        provider.cost * len(provider.requests)
    )


def test_the_cap_can_be_raised_during_a_shoot(db, storage, legal_clear) -> None:
    pid = _locked(db, cap=3.0)
    assert _shoot(pid, _Provider(), max_parallel=1)["status"] == "stopped_at_cap"
    with pytest.raises(sp.pr.ProductionError):
        sp.approve_estimate(None, pid, cost_cap_usd=3.0)
    assert sp.approve_estimate(None, pid, cost_cap_usd=20)["cost_cap_usd"] == 20
    assert _shoot(pid, _Provider())["status"] == "complete"


def test_a_failed_background_shoot_is_recorded(client, db, storage, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MEDIA_PROVIDER", "dry-run")
    pid = _locked(db)
    routes = importlib.import_module("orchestrator.routes.productions.filming")

    async def crash(*_args, **_kwargs):
        raise RuntimeError("the queue is gone")

    monkeypatch.setattr(routes.studio_shoot, "run_shoot", crash)

    async def shoot_and_wait() -> dict:
        # One event loop for both calls: TestClient ends its loop, and the job, per request.
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as api:
            started = await api.post(f"/internal/productions/{pid}/shoot", json={})
            assert started.status_code == 202
            await client.app.state.studio_tasks[pid]
            return (await api.get(f"/internal/productions/{pid}/shoot")).json()

    status = asyncio.run(shoot_and_wait())
    assert status["running"] is False
    assert status["status"] == "failed" and "queue is gone" in status["error"]


def test_the_script_waits_for_a_running_job(client, db, monkeypatch) -> None:
    pid = _locked(db)
    storage_jobs = importlib.import_module("orchestrator.storage_jobs")
    storage_jobs.claim(None, pid, "shoot", owner="another process")
    held = client.post(f"/internal/productions/{pid}/script", json={})
    assert held.status_code == 409 and "shoot" in held.text


# --- Creative QC -----------------------------------------------------------


def test_a_failed_clip_is_not_passed_when_its_redo_was_not_filmed(db, storage, monkeypatch) -> None:
    studio = _Studio({"s1": [_redo(), {"scores": GOOD}]})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    asyncio.run(engine.run_shoot(None, pid, {}, registry=_registry(_Provider())))
    broken = _registry(_Provider(always_fail=["Pip shot 1"]))
    report = asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio, registry=broken))
    assert report["status"] == "needs_decision"
    assert {"s1": "the redo was not filmed"}.items() <= {
        d.get("shot_id"): d["reason"] for d in report["decisions"]
    }.items()


def test_a_take_a_person_chose_is_not_replaced(db, storage, monkeypatch) -> None:
    studio = _Studio({"s1": [_redo()]})
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = _locked(db)
    asyncio.run(engine.run_shoot(None, pid, {}, registry=_registry(_Provider())))
    take = storage_takes.list_takes(None, pid, "s1")[-1]
    storage_takes.update_take(None, pid, take["take_id"], status="selected")
    provider = _Provider()
    asyncio.run(studio_qc.run_qc(None, pid, {}, client=studio, registry=_registry(provider)))
    assert provider.requests == []
    assert _shots(pid)["s1"]["selected_take_id"] == take["take_id"]


# --- Brief and Producer ----------------------------------------------------


def test_length_and_tier_stay_in_step() -> None:
    merged = producer.merge_brief({"tier": "short", "target_runtime_s": 90}, {"tier": "episode"})
    assert merged["target_runtime_s"] == 600
    merged = producer.merge_brief(merged, {"target_runtime_s": 5400})
    assert merged["tier"] == "feature"
    assert producer.merge_brief(merged, {"target_runtime_s": "soon"}) == merged


def test_a_brief_that_only_names_its_length_can_lock(client, db, monkeypatch) -> None:
    async def clear(**_kwargs):
        return {"flags": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", clear)
    brief = {k: v for k, v in GOOD_BRIEF.items() if k != "tier"}
    created = client.post(
        "/internal/productions",
        json={"title": "Paper Boat", "brief": {**brief, "target_runtime_s": 600}},
    ).json()
    pid = created["production_id"]
    client.post(f"/internal/productions/{pid}/rights-review", json={})
    locked = client.post(f"/internal/productions/{pid}/lock-brief", json={"cost_cap_usd": 4000})
    assert locked.status_code == 200, locked.text
    assert locked.json()["tier"] == "episode"


def test_producer_reply_with_odd_shapes_is_read() -> None:
    _reply, _updates, questions = producer.parse_producer_response(
        {
            "reply": "Hi",
            "questions": [
                {"question": "Look?", "options": "photoreal", "recommended_default": ["x"]},
                {
                    "question": "Tone?",
                    "options": ["warm", None, {"a": 1}],
                    "recommended_default": 3,
                },
            ],
        }
    )
    assert questions[0]["options"] == [] and questions[0]["recommended_default"] is None
    assert questions[1]["options"] == ["warm"] and questions[1]["recommended_default"] == "3"
    assert producer.parse_producer_response({"reply": "Hi", "questions": 4})[2] == []


# --- Models ----------------------------------------------------------------


def test_anthropic_may_write_a_whole_script(monkeypatch) -> None:
    sent: list[dict] = []
    answers = [
        {"content": [{"type": "text", "text": '{"ok": true}'}], "stop_reason": "end_turn"},
        {"content": [{"type": "text", "text": '{"scenes": [{"ti'}], "stop_reason": "max_tokens"},
    ]

    async def post(_url, *, json_payload, **_kwargs):
        sent.append(json_payload)
        return httpx.Response(200, json=answers[len(sent) - 1])

    monkeypatch.setattr(llm, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(llm, "_post_with_retry", post)

    async def run():
        transport._LAST_REPLY_TRUNCATED.set(False)
        first = await llm._call_anthropic("claude-opus-5-5", "hi", call_context="t")
        await llm._call_anthropic("claude-opus-5-5", "hi", call_context="t")
        return first, transport._LAST_REPLY_TRUNCATED.get()

    first, truncated = asyncio.run(run())
    assert first["ok"] is True and truncated
    assert sent[0]["max_tokens"] >= 16_000
