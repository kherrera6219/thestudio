import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

orchestrator_main = importlib.import_module("orchestrator.main")
orchestrator_auth = importlib.import_module("orchestrator.auth")
orchestrator_models = importlib.import_module("orchestrator.models")
orchestrator_internal = importlib.import_module("orchestrator.routes.internal")
orchestrator_operations = importlib.import_module("orchestrator.routes.operations")
orchestrator_runtime = importlib.import_module("orchestrator.runtime")

app = orchestrator_main.app


class _ClosableRedis:
    async def close(self) -> None:
        return None


class _RunningTask:
    def done(self) -> bool:
        return False


def _productions() -> list[dict]:
    """One production mid-shoot and one parked on a decision."""
    return [
        {
            "production_id": "prod-1",
            "title": "Lighthouse",
            "status": "in_production",
            "metadata": {},
            "updated_at": "2026-03-01T00:02:00+00:00",
        },
        {
            "production_id": "prod-2",
            "title": "Desert run",
            "status": "in_production",
            "metadata": {"pipeline": {"status": "shoot_stopped_at_cap"}},
            "updated_at": "2026-03-01T00:01:00+00:00",
        },
    ]


def _patch_productions(monkeypatch, productions: list[dict]) -> None:
    monkeypatch.setattr(
        orchestrator_operations.storage_productions,
        "list_productions",
        lambda *_args, **_kwargs: list(productions),
    )


async def _db_ready(_: object) -> tuple[bool, bool]:
    return True, True


@pytest.fixture(autouse=True)
def _override_auth_dependencies():
    auth_context = orchestrator_auth.AuthContext(
        api_key="test-worker-key",
        roles={"admin", "internal", "mutate", "read", "worker"},
    )
    app.dependency_overrides[orchestrator_main.MUTATION_AUTH] = lambda: auth_context
    app.dependency_overrides[orchestrator_main.INTERNAL_AUTH] = lambda: auth_context
    app.dependency_overrides[orchestrator_main.READ_AUTH] = lambda: auth_context
    yield
    app.dependency_overrides.clear()


def test_internal_provider_health_endpoint(monkeypatch) -> None:
    monkeypatch.setattr(
        orchestrator_internal,
        "get_provider_health_summary",
        lambda: {
            "schema_version": "provider_health.v1",
            "window_seconds": 300,
            "providers": {"openai": {"call_count": 1}},
            "generated_at": "2026-05-19T00:00:00+00:00",
        },
    )

    client = TestClient(app)
    response = client.get(
        "/internal/broker/provider-health",
        headers={"x-api-key": "worker-key"},
    )
    assert response.status_code == 200
    assert response.json()["providers"]["openai"]["call_count"] == 1


def test_internal_operations_endpoints(monkeypatch) -> None:
    monkeypatch.setattr(orchestrator_main, "_ensure_db_ready", _db_ready)

    async def _runtime_ready(_: object) -> tuple[bool, bool]:
        return True, True

    monkeypatch.setattr(orchestrator_main, "ensure_runtime_ready", _runtime_ready)
    _patch_productions(monkeypatch, _productions())
    monkeypatch.setattr(
        orchestrator_main.storage,
        "list_agent_heartbeats",
        lambda *_: [
            {
                "agent_id": "AGENT-01-PM",
                "state": "RUNNING",
                "queue_depth": 1,
                "workload_pct": 55,
                "active_mission_ids": ["mission-1"],
                "metadata": {"source": "test"},
                "last_heartbeat": "2026-03-01T00:00:00+00:00",
                "updated_at": "2026-03-01T00:00:00+00:00",
            }
        ],
    )
    monkeypatch.setattr(
        orchestrator_main.storage,
        "list_recent_agent_events",
        lambda *_: [
            {
                "event_id": 1,
                "agent_id": "AGENT-01-PM",
                "previous_state": "IDLE",
                "new_state": "RUNNING",
                "event_type": "AGENT_STATE_CHANGED",
                "payload": {"queue_depth": 1},
                "created_at": "2026-03-01T00:00:00+00:00",
            }
        ],
    )

    monkeypatch.setitem(app.state._state, "protocol_ready", True)
    monkeypatch.setattr(
        orchestrator_operations,
        "fetch_lane_activity",
        lambda **_: {
            "generated_at": "2026-03-01T00:00:00+00:00",
            "redis_ready": True,
            "lanes": {"alpha": {"messages_queued_total": 1.0, "dlq_depth": 0}},
        },
    )

    client = TestClient(app)
    headers = {"x-api-key": "worker-key"}

    summary = client.get("/internal/operations/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["lane_activity"]["lanes"]["alpha"]["messages_queued_total"] == 1.0

    agents = client.get(
        "/internal/operations/agents",
        headers=headers,
    )
    assert agents.status_code == 200
    payload = agents.json()
    assert payload["total_agents"] == 43
    assert len(payload["agents"]) == 43
    assert any(record["agent_id"] == "AGENT-01-PM" for record in payload["agents"])
    persona_sections = {
        "job_role",
        "education_certifications",
        "traits_skills",
        "methods_procedures",
        "tools",
        "master_instruction",
        "protocol",
        "api_configuration",
        "standards_alignment",
        "evidence_sources",
    }
    assert all("persona_profile" in record for record in payload["agents"])
    assert all(persona_sections.issubset(record["persona_profile"]) for record in payload["agents"])
    master_instructions = {
        record["persona_profile"]["master_instruction"] for record in payload["agents"]
    }
    assert len(master_instructions) == 43
    assert all(record["persona_profile"]["standards_alignment"] for record in payload["agents"])
    assert all(record["persona_profile"]["evidence_sources"] for record in payload["agents"])
    evidence_urls = [
        source["url"]
        for record in payload["agents"]
        for source in record["persona_profile"]["evidence_sources"]
    ]
    assert all(url.startswith("https://") for url in evidence_urls)
    evidence_orgs = {
        source["organization"]
        for record in payload["agents"]
        for source in record["persona_profile"]["evidence_sources"]
    }
    assert {"NIST", "OWASP", "ISO/IEC"}.issubset(evidence_orgs)

    events = client.get("/internal/operations/events?limit=5", headers=headers)
    assert events.status_code == 200
    assert events.json()[0]["event_type"] == "PRODUCTION_IN_PRODUCTION"
    assert events.json()[0]["production_id"] == "prod-1"

    agent_events = client.get("/internal/operations/agent-events?limit=5", headers=headers)
    assert agent_events.status_code == 200
    assert agent_events.json()[0]["event_type"] == "AGENT_STATE_CHANGED"

    integrations = client.get("/internal/operations/agent-integrations", headers=headers)
    assert integrations.status_code == 200
    integration_payload = integrations.json()
    assert integration_payload["total_agents"] == 43
    assert integration_payload["persona_profile_framework"] == "8-part-v1"
    assert "job_role" in integration_payload["persona_profile_sections"]
    assert "redis" in integration_payload["data_systems"]
    assert "postgresql" in integration_payload["data_systems"]
    assert "qdrant" in integration_payload["implemented_data_plane"]
    assert integration_payload["reserved_data_plane"] == []
    assert "neo4j" in integration_payload["feature_flagged_data_plane"]
    assert "object_storage" in integration_payload["feature_flagged_data_plane"]
    assert "milvus" in integration_payload["feature_flagged_data_plane"]
    assert integration_payload["planned_data_plane"] == []
    assert "openai" not in integration_payload["llm_provider_counts"]
    assert "anthropic" not in integration_payload["llm_provider_counts"]
    assert integration_payload["llm_provider_counts"]["gemini"] == 43
    assert any(record["agent_id"] == "AGENT-01-PM" for record in integration_payload["agents"])
    assert all("llm_recommendation" in record for record in integration_payload["agents"])
    assert all("persona_profile" in record for record in integration_payload["agents"])
    assert all(
        "evidence_sources" in record["persona_profile"] for record in integration_payload["agents"]
    )

    alerts = client.get("/internal/operations/alerts?limit=5", headers=headers)
    assert alerts.status_code == 200
    assert alerts.json()[0]["alert_id"] == "productions-waiting-on-you"
    assert alerts.json()[0]["production_ids"] == ["prod-2"]

    summary_payload = summary.json()
    assert summary_payload["production_status_counts"]["in_production"] == 2
    assert summary_payload["waiting_production_ids"] == ["prod-2"]
    assert "production_backlog" in payload
    assert payload["production_backlog"]["active"] == 2


def test_internal_operations_summary_survives_lane_activity_fetch_failure(monkeypatch) -> None:
    # PBLA-05 regression: a protocol-bus-mcp outage must not fail the whole
    # operations summary — lane_activity should degrade to None.
    _patch_productions(monkeypatch, [])
    monkeypatch.setitem(app.state._state, "protocol_ready", True)
    monkeypatch.setattr(
        orchestrator_operations, "fetch_lane_activity", lambda **_: None
    )

    client = TestClient(app)
    response = client.get(
        "/internal/operations/summary", headers={"x-api-key": "worker-key"}
    )

    assert response.status_code == 200
    assert response.json()["lane_activity"] is None


class _MemoryAlertAckRedis:
    """Minimal async get/set redis stand-in for the alert-ack persistence test."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool:
        self.store[key] = value
        return True


def test_alert_acknowledge_and_resolve_survive_refresh(monkeypatch) -> None:
    # Regression: Acknowledge/Mark Resolved used to only mutate Mission
    # Control's local React state — a refresh always showed "open" again
    # since the backend never persisted anything. This proves the new
    # Redis-backed ack overlay actually survives a fresh GET.
    monkeypatch.setattr(orchestrator_main, "_ensure_db_ready", _db_ready)

    async def _runtime_ready(_: object) -> tuple[bool, bool]:
        return True, True

    monkeypatch.setattr(orchestrator_main, "ensure_runtime_ready", _runtime_ready)
    _patch_productions(monkeypatch, _productions())

    fake_redis = _MemoryAlertAckRedis()
    app.state.redis = fake_redis
    app.state.protocol_ready = True
    app.state.consumer_task = _RunningTask()

    def _alert(payload: list[dict], alert_id: str) -> dict:
        return next(item for item in payload if item["alert_id"] == alert_id)

    client = TestClient(app)
    headers = {"x-api-key": "worker-key"}
    alert_id = "productions-waiting-on-you"

    first = client.get("/internal/operations/alerts?limit=5", headers=headers)
    assert first.status_code == 200
    assert _alert(first.json(), alert_id)["state"] == "open"

    ack = client.post(
        f"/internal/operations/alerts/{alert_id}/state",
        json={"state": "acknowledged"},
        headers=headers,
    )
    assert ack.status_code == 200
    assert ack.json() == {"alert_id": alert_id, "state": "acknowledged"}

    second = client.get("/internal/operations/alerts?limit=5", headers=headers)
    assert second.status_code == 200
    assert _alert(second.json(), alert_id)["state"] == "acknowledged"

    resolve = client.post(
        f"/internal/operations/alerts/{alert_id}/state",
        json={"state": "resolved"},
        headers=headers,
    )
    assert resolve.status_code == 200

    third = client.get("/internal/operations/alerts?limit=5", headers=headers)
    assert third.status_code == 200
    assert _alert(third.json(), alert_id)["state"] == "resolved"

    app.state.redis = None
    app.state.protocol_ready = False
    app.state.consumer_task = None


def test_alert_state_update_rejects_invalid_state(monkeypatch) -> None:
    monkeypatch.setattr(orchestrator_main, "_ensure_db_ready", _db_ready)

    async def _runtime_ready(_: object) -> tuple[bool, bool]:
        return True, True

    monkeypatch.setattr(orchestrator_main, "ensure_runtime_ready", _runtime_ready)
    app.state.redis = _MemoryAlertAckRedis()

    client = TestClient(app)
    response = client.post(
        "/internal/operations/alerts/productions-waiting-on-you/state",
        json={"state": "open"},
        headers={"x-api-key": "worker-key"},
    )
    assert response.status_code == 422

    app.state.redis = None


class _FakeRepoIndexConnection:
    """Minimal DB-connection double for storage.get_connection() in the
    repo-import-index route -- only the context-manager protocol is used."""

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False
