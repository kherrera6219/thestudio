import asyncio
import importlib
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

orchestrator_main = importlib.import_module("orchestrator.main")
orchestrator_models = importlib.import_module("orchestrator.models")
orchestrator_heartbeat = importlib.import_module("orchestrator.heartbeat_service")
orchestrator_internal = importlib.import_module("orchestrator.routes.internal")
orchestrator_operations = importlib.import_module("orchestrator.routes.operations")

MissionEvent = orchestrator_models.MissionEvent
MissionRecord = orchestrator_models.MissionRecord
MissionState = orchestrator_models.MissionState
AgentHeartbeatUpsert = orchestrator_models.AgentHeartbeatUpsert


def _mission(
    mission_id: str,
    *,
    state: MissionState = MissionState.running,
    language: str = "python",
    metadata: dict[str, Any] | None = None,
) -> MissionRecord:
    return MissionRecord(
        mission_id=mission_id,
        prompt="Build API",
        requested_target_language=language,
        metadata=metadata or {},
        state=state,
        created_at="2026-03-01T00:00:00+00:00",
    )


def test_readyz_covers_optional_dependency_failures(monkeypatch) -> None:
    app = orchestrator_main.app
    original_settings = app.state.settings
    original_consumer_task = getattr(app.state, "consumer_task", None)
    original_protocol_ready = getattr(app.state, "protocol_ready", False)
    try:
        app.state.settings = replace(
            app.state.settings,
            qdrant_enabled=True,
            milvus_enabled=True,
            neo4j_enabled=True,
            object_storage_enabled=True,
        )
        app.state.protocol_ready = True
        app.state.consumer_task = SimpleNamespace(done=lambda: False)

        async def _runtime_ready(_app: Any) -> tuple[bool, bool]:
            return True, True

        monkeypatch.setattr(orchestrator_main, "ensure_runtime_ready", _runtime_ready)
        monkeypatch.setattr(orchestrator_main.qdrant_store, "qdrant_ready", lambda *_: False)
        monkeypatch.setattr(orchestrator_main.milvus_store, "milvus_ready", lambda *_: True)
        monkeypatch.setattr(orchestrator_main.neo4j_store, "neo4j_ready", lambda *_: True)
        monkeypatch.setattr(orchestrator_main.object_store, "object_storage_ready", lambda *_: True)

        client = TestClient(app)
        response = client.get("/readyz")
        assert response.status_code == 503
        assert response.json()["detail"]["qdrant_ready"] is False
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

    monkeypatch.setattr(orchestrator_main.EnvelopeValidator, "load", classmethod(_boom))

    orchestrator_main._initialize_app_state(app)

    assert app.state.protocol_ready is False
    assert app.state.envelope_validator is None
    assert "OSError" in (app.state.protocol_error or "")


def test_build_non_pod_heartbeat_payloads_routes_support_agents() -> None:
    payloads = orchestrator_heartbeat._build_non_pod_heartbeat_payloads(
        runtime={
            "redis_ready": True,
            "db_ready": True,
            "protocol_ready": True,
            "consumer_running": True,
        },
        missions=[
            _mission("mission-active-python", state=MissionState.running, language="python"),
            _mission("mission-active-go", state=MissionState.queued, language="go"),
            _mission("mission-verified", state=MissionState.verified, language="typescript"),
            _mission("mission-complete", state=MissionState.complete, language="rust"),
        ],
    )

    tester = next(payload for payload in payloads if payload.agent_id == "AGENT-10-TESTER")
    deploy = next(payload for payload in payloads if payload.agent_id == "AGENT-11-DEPLOY")
    hardware = next(payload for payload in payloads if payload.agent_id == "AGENT-09-HW")
    pm = next(payload for payload in payloads if payload.agent_id == "AGENT-01-PM")

    assert "mission-verified" in tester.active_mission_ids
    # Deployment readiness runs as a mission leaves VERIFIED; finished missions
    # are not queued work for it.
    assert "mission-verified" in deploy.active_mission_ids
    assert "mission-complete" not in deploy.active_mission_ids
    assert "mission-active-go" in hardware.active_mission_ids
    assert "mission-active-python" in pm.active_mission_ids


def test_build_non_pod_heartbeat_payloads_ignores_blocked_and_system_missions() -> None:
    blocked_meta = {"last_chain_event_type": "MISSION_COMPLETION_BLOCKED"}
    payloads = orchestrator_heartbeat._build_non_pod_heartbeat_payloads(
        runtime={
            "redis_ready": True,
            "db_ready": True,
            "protocol_ready": True,
            "consumer_running": True,
        },
        missions=[
            _mission("mission-blocked", state=MissionState.verified, metadata=blocked_meta),
            _mission("__knowledge_lake__", state=MissionState.complete),
        ],
    )

    for payload in payloads:
        assert payload.active_mission_ids == [], payload.agent_id
        assert payload.queue_depth == 0, payload.agent_id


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
        orchestrator_main._upsert_agent_heartbeat(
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
    assert _state_for_agent(category="executive", short_code="CEO", queue_depth=1, runtime={**runtime_base, "db_ready": False}) == "ERROR"

    # protocol_ready=False for executive / pod_manager / pod_audit
    assert _state_for_agent(category="executive", short_code="CEO", queue_depth=1, runtime={**runtime_base, "protocol_ready": False}) == "ERROR"

    # redis_ready=False for BROKER / IS / CEO
    assert _state_for_agent(category="support", short_code="BROKER", queue_depth=1, runtime={**runtime_base, "redis_ready": False}) == "ERROR"


    # queue_depth <= 0
    assert _state_for_agent(category="support", short_code="ACC", queue_depth=0, runtime=runtime_base) == "IDLE"

    # verifying categories
    assert _state_for_agent(category="pod_audit", short_code="AUDA", queue_depth=2, runtime=runtime_base) == "VERIFYING"
    assert _state_for_agent(category="support", short_code="TESTER", queue_depth=2, runtime=runtime_base) == "VERIFYING"

    # running categories
    assert _state_for_agent(category="interface", short_code="PM", queue_depth=2, runtime=runtime_base) == "RUNNING"

    # active categories
    assert _state_for_agent(category="support", short_code="HW", queue_depth=2, runtime=runtime_base) == "ACTIVE"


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

    monkeypatch.setattr("orchestrator.main._initialize_app_state", lambda _app: None)
    async def _mock_ensure(_app):
        return (True, True)
    monkeypatch.setattr(orchestrator_heartbeat, "ensure_runtime_ready", _mock_ensure)
    monkeypatch.setattr(orchestrator_heartbeat.storage, "list_missions", lambda _s, _l: [])

    upsert_calls = []
    async def _mock_upsert(_app, payload, emit_stream_event):
        upsert_calls.append(payload.agent_id)
        return {}
    monkeypatch.setattr(orchestrator_heartbeat, "_upsert_agent_heartbeat", _mock_upsert)

    async def _mock_sleep(_secs):
        raise asyncio.CancelledError()
    monkeypatch.setattr(asyncio, "sleep", _mock_sleep)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(orchestrator_heartbeat.agent_heartbeat_loop(app))

    assert len(upsert_calls) > 0


def test_probe_optional_stores_runs_concurrently_and_bounds_hangs(monkeypatch) -> None:
    import time

    settings = SimpleNamespace(
        qdrant_enabled=True,
        qdrant_timeout_seconds=0.5,
        milvus_enabled=True,
        milvus_timeout_seconds=0.5,
        neo4j_enabled=True,
        neo4j_timeout_seconds=0.5,
        object_storage_enabled=True,
        object_storage_timeout_seconds=0.5,
    )

    def _hung_milvus(_s):
        time.sleep(1.5)
        return True

    def _slow_qdrant(_s):
        time.sleep(0.3)
        return True

    monkeypatch.setattr(orchestrator_main.qdrant_store, "qdrant_ready", _slow_qdrant)
    monkeypatch.setattr(orchestrator_main.milvus_store, "milvus_ready", _hung_milvus)
    monkeypatch.setattr(orchestrator_main.neo4j_store, "neo4j_ready", _slow_qdrant)
    monkeypatch.setattr(orchestrator_main.object_store, "object_storage_ready", _slow_qdrant)

    async def _run():
        started = time.perf_counter()
        res = await orchestrator_main.probe_optional_stores(settings, only_when_enabled=True)
        return res, time.perf_counter() - started

    (q, m, n, o), elapsed = asyncio.run(_run())
    assert (q, m, n, o) == (True, False, True, True)
    assert elapsed < 1.35
