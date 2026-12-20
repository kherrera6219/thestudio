import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

agent_personas = importlib.import_module("orchestrator.agent_personas")
agent_registry = importlib.import_module("orchestrator.agent_registry")

AgentPersona = agent_personas.AgentPersona
AGENT_PERSONAS = agent_personas.AGENT_PERSONAS
ROSTER = agent_registry.active_roster()


def test_every_roster_role_has_a_persona_and_nothing_else_does() -> None:
    assert set(AGENT_PERSONAS) == {a.agent_id for a in ROSTER}
    assert len(AGENT_PERSONAS) == 38


def test_persona_records_are_well_formed() -> None:
    for agent in ROSTER:
        persona = AGENT_PERSONAS[agent.agent_id]
        assert isinstance(persona, AgentPersona)
        assert persona.agent_id == agent.agent_id
        assert persona.short_code == agent.short_code
        assert persona.title == agent.name
        assert persona.primary_function == agent.role
        assert persona.scope
        assert persona.master_instruction
        assert persona.primary_protocol
        assert persona.cache_hints == ["Locked brief", "Style bible"]


def test_agent_persona_accessor() -> None:
    first = ROSTER[0]
    assert agent_personas.get_agent_persona(first.agent_id) is AGENT_PERSONAS[first.agent_id]
    assert agent_personas.get_agent_persona("AGENT-01-PM") is None


def test_find_agent_is_case_insensitive_and_studio_only() -> None:
    assert agent_registry.find_agent("studio-01-producer").short_code == "PRODUCER"
    assert agent_registry.find_agent("AGENT-01-PM") is None
    assert agent_registry.find_agent("") is None
    assert agent_registry.find_agent(None) is None


def test_roster_agents_expose_audit_fields() -> None:
    for agent in ROSTER:
        assert agent.pod_assignment == agent.pod
        assert agent.language_keys == agent.specialties
        assert agent.runtime_class == "synthesized_heartbeat"
