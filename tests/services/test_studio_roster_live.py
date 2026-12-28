"""The studio roster is the live agent registry (build-out PRs 3 and 10d)."""

from __future__ import annotations

import importlib
from datetime import UTC, datetime

import pytest

agent_registry = importlib.import_module("orchestrator.agent_registry")
agent_integrations = importlib.import_module("orchestrator.agent_integrations")
agent_personas = importlib.import_module("orchestrator.agent_personas")
heartbeat_service = importlib.import_module("orchestrator.heartbeat_service")
orchestrator_main = importlib.import_module("orchestrator.main")
operations = importlib.import_module("orchestrator.routes.operations")
llm_agents = importlib.import_module("orchestrator.llm_delegation.agents")
roster = importlib.import_module("orchestrator.studio.roster")
personas = importlib.import_module("orchestrator.studio.personas")
activity = importlib.import_module("orchestrator.studio.activity")
workload = importlib.import_module("orchestrator.studio.workload")
studio_intake = importlib.import_module("orchestrator.studio_intake")

RUNTIME = {
    "redis_ready": True,
    "db_ready": True,
    "protocol_ready": True,
    "consumer_running": True,
    "object_storage_ready": True,
}


@pytest.fixture
def gemini_only(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_PROVIDER", "OPENAI_API_KEY", "GEMINI_MODEL", "OPENAI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")


def test_the_roster_is_studio_only() -> None:
    assert agent_registry.active_roster() == roster.STUDIO_ROSTER
    assert len(agent_registry.active_roster()) == 38
    assert agent_registry.find_agent(" studio-02-director ").name == "Director"
    assert agent_registry.find_agent("AGENT-01-PM") is None
    assert agent_registry.find_agent(None) is None
    assert heartbeat_service._roster() == roster.STUDIO_ROSTER
    default = agent_registry.AgentDefinition(1, "X-1", "X", "X", "t", "p", "r", "specialist")
    assert default.runtime_class == "synthesized_heartbeat"


def test_every_role_has_a_tier_and_a_build_pr() -> None:
    assert set(roster.STUDIO_MODEL_TIER) == set(roster.STUDIO_ROSTER_BY_ID)
    assert set(roster.ONLINE_IN_BUILD_PR) == set(roster.STUDIO_ROSTER_BY_ID)
    assert roster.model_tier("STUDIO-02-DIRECTOR") == "flagship"
    assert roster.model_tier("STUDIO-01-PRODUCER") == "advanced"
    assert roster.model_tier("STUDIO-29-LINE-PRODUCER") == "economy"
    assert roster.is_online("STUDIO-01-PRODUCER")
    assert roster.is_online("STUDIO-02-DIRECTOR")
    assert roster.is_online("STUDIO-20-VFX")  # online in build-out PR 11
    assert not roster.is_online("STUDIO-20-VFX", progress=10)
    assert all(roster.is_online(agent_id) for agent_id in roster.ONLINE_IN_BUILD_PR)


def test_every_studio_role_has_a_film_persona() -> None:
    for agent in roster.STUDIO_ROSTER:
        persona = agent_personas.AGENT_PERSONAS[agent.agent_id]
        assert persona.title == agent.name
        assert persona.scope == personas.STUDIO_PERSONAS[agent.short_code].scope
        assert persona.methods_procedures
        prompt = agent_personas.build_agent_system_prompt(agent)
        assert agent.name in prompt
        assert "theStudio" in prompt
        assert "no likeness of a real person" in prompt
        assert "Refined-IR" not in prompt


def test_department_roles_name_their_department() -> None:
    dp = roster.get_studio_agent("STUDIO-14-DP")
    assert "in the Camera and Shots department" in personas.studio_master_instruction(dp)
    producer = roster.get_studio_agent("STUDIO-01-PRODUCER")
    assert "department" not in personas.studio_master_instruction(producer).split(".")[0]


def test_studio_persona_profile_lists_studio_tools() -> None:
    record = agent_integrations.build_agent_integration_record(
        roster.get_studio_agent("STUDIO-24-COMPOSER")
    )
    tools = record["persona_profile"]["tools"]
    assert "Music model" in tools
    assert not any("ruff" in str(t).lower() for t in tools)


def test_roles_route_to_models_by_tier(gemini_only: None) -> None:
    def model(agent_id: str) -> str:
        return llm_agents._agent_recommendation(agent_id)["model"]

    assert model("STUDIO-02-DIRECTOR") == "gemini-4-carbon"
    assert model("STUDIO-30-LEGAL") == "gemini-4-carbon"
    assert model("STUDIO-01-PRODUCER") == "gemini-4-neon"
    assert model("STUDIO-29-LINE-PRODUCER") == "gemini-helium"
    assert llm_agents._agent_recommendation("studio-02-director")["agent_id"] == (
        "STUDIO-02-DIRECTOR"
    )
    for agent in roster.STUDIO_ROSTER:
        assert model(agent.agent_id)


def test_roles_route_to_openai_by_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    director = llm_agents._agent_recommendation("STUDIO-02-DIRECTOR")
    archivist = llm_agents._agent_recommendation("STUDIO-32-ARCHIVIST")
    assert director["profile"] == "openai_deep_audit"
    assert archivist["profile"] == "openai_instant_ops"


def test_studio_system_prompt_is_used_for_model_calls() -> None:
    prompt = llm_agents._system_prompt_for_agent("STUDIO-30-LEGAL")
    assert prompt is not None and "Legal and Clearances" in prompt


def test_intake_uses_studio_roles() -> None:
    assert studio_intake.PRODUCER_AGENT_ID == "STUDIO-01-PRODUCER"
    assert studio_intake.LEGAL_AGENT_ID == "STUDIO-30-LEGAL"
    assert agent_registry.find_agent(studio_intake.PRODUCER_AGENT_ID) is not None
    assert agent_registry.find_agent(studio_intake.LEGAL_AGENT_ID) is not None


def test_integrations_snapshot_reports_the_studio_roster() -> None:
    snapshot = agent_integrations.build_agent_integrations_snapshot()
    assert snapshot["total_agents"] == 38


def test_studio_heartbeats_cover_every_role() -> None:
    payloads = heartbeat_service._build_non_pod_heartbeat_payloads(runtime=RUNTIME)
    assert {p.agent_id for p in payloads} == set(roster.STUDIO_ROSTER_BY_ID)
    for payload in payloads:
        assert payload.queue_depth == 0
        assert payload.state == "IDLE"
        assert payload.metadata["live_health_probe"] is False


def test_studio_heartbeats_carry_production_work() -> None:
    activity.reset()
    with activity.for_production("prod-1"), activity.working("PRODUCER"):
        payloads = heartbeat_service._build_non_pod_heartbeat_payloads(runtime=RUNTIME)
    activity.reset()
    by_id = {p.agent_id: p for p in payloads}
    producer = by_id["STUDIO-01-PRODUCER"]
    assert producer.active_mission_ids == ["prod-1"]
    assert producer.queue_depth == 1
    assert by_id["STUDIO-02-DIRECTOR"].active_mission_ids == []


def test_operations_snapshot_shows_the_studio_roster() -> None:
    snapshot = operations._build_operations_agents_snapshot(
        generated_at=datetime.now(UTC),
        runtime=RUNTIME,
        production_backlog=workload.backlog([], counts={}),
        agent_heartbeats=[],
    )
    assert snapshot["roster"] == "studio"
    assert snapshot["total_agents"] == 38
    assert snapshot["production_backlog"]["active"] == 0
    by_id = {a["agent_id"]: a for a in snapshot["agents"]}
    director = by_id["STUDIO-02-DIRECTOR"]
    assert director["model_tier"] == "flagship"
    assert director["online"] is True
    assert director["online_in_build_pr"] == 3
    editor = by_id["STUDIO-20-VFX"]
    assert editor["online"] is True
    assert editor["online_in_build_pr"] == 11
    assert editor["runtime_class"] == "synthesized_heartbeat"
    assert editor["live_health_probe"] is False
    assert set(snapshot["pod_counts"]) == {
        "User Interface",
        "Executive",
        "Story",
        "Art and Look",
        "Camera and Shots",
        "Sound and Post",
        "Support Ring",
    }
