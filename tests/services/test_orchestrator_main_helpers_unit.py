import asyncio
import importlib
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

orchestrator_main = importlib.import_module("orchestrator.main")
heartbeat_service = importlib.import_module("orchestrator.heartbeat_service")
readiness = importlib.import_module("orchestrator.readiness")
orchestrator_models = importlib.import_module("orchestrator.models")
orchestrator_heartbeat = importlib.import_module("orchestrator.heartbeat_service")
orchestrator_internal = importlib.import_module("orchestrator.routes.internal")
orchestrator_operations = importlib.import_module("orchestrator.routes.operations")

AgentHeartbeatUpsert = orchestrator_models.AgentHeartbeatUpsert


def test_readyz_covers_optional_dependency_failures(monkeypatch) -> None:
    app = orchestrator_main.app
    original_settings = app.state.settings
    original_consumer_task = getattr(app.state, "consumer_task", None)
    original_protocol_ready = getattr(app.state, "protocol_ready", False)
    try:
        app.state.settings = replace(
            app.state.settings,
            object_storage_enabled=True,
        )
        app.state.protocol_ready = True
        app.state.consumer_task = SimpleNamespace(done=lambda: False)

        async def _runtime_ready(_app: Any) -> tuple[bool, bool]:
            return True, True

        monkeypatch.setattr(readiness, "ensure_runtime_ready", _runtime_ready)
        monkeypatch.setattr(readiness.object_store, "object_storage_ready", lambda *_: False)

        client = TestClient(app)
        response = client.get("/readyz")
        assert response.status_code == 503
        assert response.json()["detail"]["object_storage_ready"] is False
    finally:
        app.state.settings = original_settings
        app.state.consumer_task = original_consumer_task
        app.state.protocol_ready = original_protocol_ready


def test_initialize_app_state_degrades_when_validator_load_raises(monkeypatch) -> None:
    """A non-ProtocolValidationError during validator load must not crash startup.

    Regression: a malformed/unreadable schema or topics file (e.g. raising
    OSError / JSONDecodeError) previously propagated out of _initialize_app_state
    — which runs at module import — taking the whole orchestrator process down so
    even /health could not be served. It must instead degrade to not-ready.
    """
    from fastapi import FastAPI

    app = FastAPI()

    def _boom(_cls: Any, _settings: Any) -> Any:
        raise OSError("schema file is unreadable")

    monkeypatch.setattr(readiness.EnvelopeValidator, "load", classmethod(_boom))

    readiness.initialize_app_state(app)

    assert app.state.protocol_ready is False
    assert app.state.envelope_validator is None
    assert "OSError" in (app.state.protocol_error or "")


def test_build_non_pod_heartbeat_payloads_reports_running_steps() -> None:
    activity = importlib.import_module("orchestrator.studio.activity")
    runtime = {
        "redis_ready": True,
        "db_ready": True,
        "protocol_ready": True,
        "consumer_running": True,
    }
    activity.reset()
    with activity.for_production("prod-1"), activity.working("DIRECTOR"):
        payloads = orchestrator_heartbeat._build_non_pod_heartbeat_payloads(runtime=runtime)
    activity.reset()

    assert payloads
    for payload in payloads:
        expected = ["prod-1"] if payload.agent_id == "STUDIO-02-DIRECTOR" else []
        assert payload.active_mission_ids == expected, payload.agent_id
        assert payload.metadata["work_kind"] == "production"


def test_emit_agent_telemetry_event_publishes_error_priority_payload() -> None:
    writes: list[tuple[str, dict[str, Any], int, bool]] = []

    class _Redis:
        async def xadd(
            self,
            stream: str,
            fields: dict[str, Any],
            maxlen: int | None = None,
            approximate: bool = False,
        ) -> str:
            writes.append((stream, fields, maxlen, approximate))
            return "1-0"

    validator_calls: list[dict[str, Any]] = []

    class _Validator:
        def validate(self, envelope: dict[str, Any]) -> None:
            validator_calls.append(envelope)

    app = SimpleNamespace(
        state=SimpleNamespace(
            envelope_validator=_Validator(),
            redis=_Redis(),
            protocol_ready=True,
            redis_ready=True,
            settings=SimpleNamespace(state_stream="missions.state", max_stream_len=42),
        )
    )
    record = {
        "agent_id": "AGENT-14-PYTHON",
        "state": "ERROR",
        "queue_depth": 2,
        "workload_pct": 80,
        "active_mission_ids": ["mission-1"],
        "last_heartbeat": "2026-03-01T00:00:00+00:00",
        "metadata": {"producer": "worker-runtime"},
    }

    asyncio.run(
        orchestrator_heartbeat._emit_agent_telemetry_event(
            app,
            record=record,
            event_type="AGENT_STATE_CHANGED",
        )
    )

    assert validator_calls[0]["priority"] == "HIGH"
    assert validator_calls[0]["producer"] == "worker-runtime"
    assert writes[0][0] == "missions.state"
    assert writes[0][2] == 42


def test_upsert_agent_heartbeat_handles_emit_failures(monkeypatch) -> None:
    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace()))
    payload = AgentHeartbeatUpsert(agent_id="AGENT-01-PM", state="RUNNING")

    monkeypatch.setattr(
        orchestrator_main.storage,
        "upsert_agent_heartbeat",
        lambda *_args: {"agent_id": "AGENT-01-PM", "state_changed": True},
    )

    async def _emit(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("stream unavailable")

    monkeypatch.setattr(orchestrator_heartbeat, "_emit_agent_telemetry_event", _emit)

    record = asyncio.run(
        heartbeat_service._upsert_agent_heartbeat(
            app,
            payload,
            emit_stream_event=True,
        )
    )

    assert record["agent_id"] == "AGENT-01-PM"


def test_probe_agent_health_and_process_rss() -> None:
    from orchestrator.heartbeat_service import get_process_rss_bytes, probe_agent_health

    rss = get_process_rss_bytes()
    assert isinstance(rss, int)
    assert rss >= 0

    class _MockAgent:
        agent_id = "AGENT-99-TEST"
        name = "Test Agent"
        tier = "support"

    probe = probe_agent_health(_MockAgent())
    assert probe["live_health_probe"] is True
    assert probe["is_healthy"] is True
    assert probe["latency_ms"] > 0.0
    assert probe["rss_bytes"] >= 0

    # Unhealthy agent probe
    class _BadAgent:
        agent_id = ""
        name = None
        tier = None

    bad_probe = probe_agent_health(_BadAgent())
    assert bad_probe["live_health_probe"] is True
    assert bad_probe["is_healthy"] is False

    class _SynthesizedAgent:
        agent_id = "AGENT-98-SYNTH"
        name = "Synthesized Agent"
        tier = "support"
        runtime_class = "synthesized_heartbeat"

    synth_probe = probe_agent_health(_SynthesizedAgent())
    assert synth_probe["live_health_probe"] is False
    assert synth_probe["latency_ms"] is None
    assert synth_probe["rss_bytes"] is None


def test_state_for_agent_branches() -> None:
    from orchestrator.heartbeat_service import _state_for_agent

    runtime_base = {
        "redis_ready": True,
        "db_ready": True,
        "protocol_ready": True,
        "consumer_running": True,
    }

    # db_ready=False
    assert (
        _state_for_agent(
            category="executive",
            short_code="CEO",
            queue_depth=1,
            runtime={**runtime_base, "db_ready": False},
        )
        == "ERROR"
    )

    # protocol_ready=False for executive / pod_manager / pod_audit
    assert (
        _state_for_agent(
            category="executive",
            short_code="CEO",
            queue_depth=1,
            runtime={**runtime_base, "protocol_ready": False},
        )
        == "ERROR"
    )

    # queue_depth <= 0
    assert (
        _state_for_agent(category="support", short_code="ACC", queue_depth=0, runtime=runtime_base)
        == "IDLE"
    )

    # verifying categories
    assert (
        _state_for_agent(
            category="pod_audit", short_code="AUDA", queue_depth=2, runtime=runtime_base
        )
        == "VERIFYING"
    )
    assert (
        _state_for_agent(
            category="support", short_code="LEGAL", queue_depth=2, runtime=runtime_base
        )
        == "VERIFYING"
    )

    # running categories
    assert (
        _state_for_agent(category="interface", short_code="PM", queue_depth=2, runtime=runtime_base)
        == "RUNNING"
    )

    # active categories
    assert (
        _state_for_agent(category="support", short_code="HW", queue_depth=2, runtime=runtime_base)
        == "ACTIVE"
    )


def test_workload_for_agent_branches() -> None:
    from orchestrator.heartbeat_service import _workload_for_agent

    assert _workload_for_agent(category="support", state="ERROR", queue_depth=5) == 0
    assert _workload_for_agent(category="support", state="PAUSED", queue_depth=5) == 40
    assert _workload_for_agent(category="support", state="IDLE", queue_depth=0) == 6
    assert _workload_for_agent(category="interface", state="RUNNING", queue_depth=2) == 42 + 2 * 14


def test_heartbeat_service_upsert_direct(monkeypatch) -> None:
    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace()))
    payload = AgentHeartbeatUpsert(agent_id="AGENT-01-PM", state="RUNNING")

    monkeypatch.setattr(
        orchestrator_heartbeat.storage,
        "upsert_agent_heartbeat",
        lambda *_args: {"agent_id": "AGENT-01-PM", "state_changed": True},
    )

    calls = []

    async def _emit(*_args: Any, **_kwargs: Any) -> None:
        calls.append("emitted")

    monkeypatch.setattr(orchestrator_heartbeat, "_emit_agent_telemetry_event", _emit)

    record = asyncio.run(
        orchestrator_heartbeat._upsert_agent_heartbeat(
            app,
            payload,
            emit_stream_event=True,
        )
    )
    assert record["agent_id"] == "AGENT-01-PM"
    assert calls == ["emitted"]


def test_agent_heartbeat_loop_iteration(monkeypatch) -> None:
    app = SimpleNamespace(
        state=SimpleNamespace(
            settings=SimpleNamespace(),
            redis_ready=True,
            db_ready=True,
            protocol_ready=True,
            consumer_task=None,
        )
    )

    monkeypatch.setattr("orchestrator.readiness.initialize_app_state", lambda _app: None)

    async def _mock_ensure(_app):
        return (True, True)

    monkeypatch.setattr(orchestrator_heartbeat, "ensure_runtime_ready", _mock_ensure)
    counted: list[str] = []
    monkeypatch.setattr(
        orchestrator_heartbeat.storage_backlog,
        "status_counts",
        lambda _s: counted.append("counted") or {"draft": 1},
    )
    jobs: list[dict[str, Any]] = []
    monkeypatch.setattr(orchestrator_heartbeat.storage_job_views, "running_jobs", lambda _s: jobs)

    written: list[list[str]] = []

    def _save(_settings, beats, at):
        written.append([beat["state"] for beat in beats])
        return [{**beat, "last_heartbeat": at, "state_changed": True} for beat in beats]

    monkeypatch.setattr(orchestrator_heartbeat.storage, "save_heartbeats", _save)

    told: list[str] = []

    async def _emit(_app, *, record, event_type):
        assert record["agent_id"] and record["last_heartbeat"]
        told.append(event_type)

    monkeypatch.setattr(orchestrator_heartbeat, "_emit_agent_telemetry_event", _emit)

    clock = {"now": 1000.0}
    monkeypatch.setattr(orchestrator_heartbeat.time, "monotonic", lambda: clock["now"])
    rounds: list[int] = []

    async def _next_round(seconds):
        rounds.append(len(written))
        clock["now"] += seconds
        if len(rounds) == 2:  # a film starts
            jobs.append({"job_id": "j", "production_id": "p", "roles": ["DIRECTOR"]})
        if len(rounds) == 3:
            clock["now"] += orchestrator_heartbeat.AGENT_HEARTBEAT_REFRESH_SECONDS
        if len(rounds) == 4:
            raise asyncio.CancelledError()

    monkeypatch.setattr(asyncio, "sleep", _next_round)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(orchestrator_heartbeat.agent_heartbeat_loop(app))

    # Written at the start, not when nothing changed, at once when a film starts, and again
    # after a while. The live pages are told every time, and of a change only once.
    assert rounds == [1, 1, 2, 3]
    assert written[0] != written[1] == written[2]
    assert len(counted) == 3
    roles = len(written[0])
    assert len(told) == 4 * roles
    assert told[roles : 2 * roles] == ["AGENT_HEARTBEAT"] * roles


def test_probe_object_storage_gives_up_on_a_store_that_hangs(monkeypatch) -> None:
    def _hung(_settings):
        time.sleep(1.5)
        return True

    monkeypatch.setattr(readiness.object_store, "object_storage_ready", _hung)
    on = SimpleNamespace(object_storage_enabled=True, object_storage_timeout_seconds=0.5)
    off = SimpleNamespace(object_storage_enabled=False)

    async def _run():
        started = time.perf_counter()
        ready = await readiness.probe_object_storage(on)
        return (
            ready,
            time.perf_counter() - started,
            await readiness.probe_object_storage(off),
        )

    ready, elapsed, switched_off = asyncio.run(_run())
    assert ready is False
    assert elapsed < 1.35
    assert switched_off is None
