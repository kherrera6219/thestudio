"""Coverage for role-tiered model routing and per-agent vault overrides in agent_integrations.

``agent_integrations.py`` carries a 100% module coverage floor
(``scripts/check_coverage_thresholds.py``). These tests cover the tiered model
helpers for every provider and the vault paths in
``_llm_recommendation_for_agent`` that the older suites never exercised.
"""

from __future__ import annotations

import json

import pytest
from orchestrator import agent_integrations as ai
from orchestrator.agent_registry import active_roster
from orchestrator.llm_delegation.config import current_vault_secrets

_AGENTS = {a.agent_id: a for a in active_roster()}
CEO = _AGENTS["STUDIO-02-DIRECTOR"]  # flagship tier
BROKER = _AGENTS["STUDIO-29-LINE-PRODUCER"]  # economy tier
PM = _AGENTS["STUDIO-01-PRODUCER"]  # advanced tier


@pytest.fixture
def vault():
    tokens = []

    def _set(data):
        tokens.append(current_vault_secrets.set(data))

    yield _set
    for token in reversed(tokens):
        current_vault_secrets.reset(token)


@pytest.mark.parametrize(
    ("agent_id", "gemini", "openai", "claude"),
    [
        ("STUDIO-02-DIRECTOR", "gemini-4-carbon", "gpt-6.3-astra", "claude-fable-5-2"),
        ("STUDIO-29-LINE-PRODUCER", "gemini-4-hydrogen", "gpt-6-luna", "claude-haiku-5-5"),
        ("STUDIO-01-PRODUCER", "gemini-4-neon", "gpt-6.2-sol", "claude-opus-5-5"),
        ("STUDIO-99-UNKNOWN", "gemini-4-neon", "gpt-6.2-sol", "claude-opus-5-5"),
    ],
)
def test_tiered_models_for_every_provider(agent_id, gemini, openai, claude):
    assert ai.gemini_tiered_model_for_agent(agent_id) == gemini
    assert ai.openai_tiered_model_for_agent(agent_id) == openai
    assert ai.claude_tiered_model_for_agent(agent_id) == claude
    assert ai.tiered_model_for_agent("OpenAI", agent_id) == openai
    assert ai.tiered_model_for_agent("anthropic", agent_id) == claude
    assert ai.tiered_model_for_agent("", agent_id) == gemini


def test_agent_routes_json_override_matches_case_insensitively(vault):
    vault(
        {
            "agent_routes_json": json.dumps(
                {"studio-02-director": {"provider": "anthropic", "model": "claude-opus-5-5"}}
            )
        }
    )
    rec = ai._llm_recommendation_for_agent(CEO)
    assert rec["profile"] == "agent_vault_override"
    assert rec["provider"] == "anthropic" and rec["model"] == "claude-opus-5-5"


def test_agent_routes_dict_with_tiered_sentinel_is_ignored(vault, monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    vault({"agent_routes": {"STUDIO-02-DIRECTOR": {"provider": "gemini", "model": "tiered"}}})
    rec = ai._llm_recommendation_for_agent(CEO)
    assert rec["profile"] != "agent_vault_override"


def test_invalid_or_non_dict_agent_routes_json_is_ignored(vault, monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    vault({"agent_routes_json": "{not json"})
    assert ai._llm_recommendation_for_agent(CEO)["profile"] != "agent_vault_override"
    vault({"agent_routes_json": json.dumps(["not", "a", "dict"])})
    assert ai._llm_recommendation_for_agent(CEO)["profile"] != "agent_vault_override"
    vault({"agent_routes": {"AGENT-99-OTHER": {"provider": "openai", "model": "x"}}})
    assert ai._llm_recommendation_for_agent(CEO)["profile"] != "agent_vault_override"


def test_openai_tiered_vault_route(vault):
    vault({"llm_provider": "openai", "llm_model": "tiered"})
    economy = ai._llm_recommendation_for_agent(BROKER)
    assert economy["model"] == "gpt-6-luna"
    assert economy["reasoning_effort"] == "low"
    assert economy["fallback_model"] == "gpt-6.2-sol"
    advanced = ai._llm_recommendation_for_agent(PM)
    assert advanced["model"] == "gpt-6.2-sol"
    assert advanced["reasoning_effort"] == "high"
    assert advanced["fallback_model"] == "gpt-6-luna"
    assert advanced["profile"] == "openai_tiered_advanced"


def test_claude_tiered_vault_route(vault):
    vault({"llm_provider": "anthropic", "llm_model": "claude-tiered"})
    economy = ai._llm_recommendation_for_agent(BROKER)
    assert economy["model"] == "claude-haiku-5-5"
    assert economy["thinking_level"] == "low"
    assert economy["fallback_model"] == "claude-opus-5-5"
    advanced = ai._llm_recommendation_for_agent(PM)
    assert advanced["model"] == "claude-opus-5-5"
    assert advanced["fallback_model"] == "claude-haiku-5-5"
    flagship = ai._llm_recommendation_for_agent(CEO)
    assert flagship["model"] == "claude-fable-5-2"
    assert flagship["profile"] == "claude_tiered_flagship"


def test_openai_fallback_keeps_profile_model_when_openai_model_unset(vault, monkeypatch):
    vault({})
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    rec = ai._llm_recommendation_for_agent(CEO)
    assert rec["provider"] == "openai"
    expected = ai._LLM_PROFILES[rec["profile"]]
    assert rec["model"] == expected["model"]
    if expected.get("fallback_provider") == "openai":
        assert rec["fallback_model"] == expected["fallback_model"]


def test_gemini_profile_with_openai_fallback_keeps_fallback_when_unset(monkeypatch):
    profile = dict(ai._LLM_PROFILES["gemini_neon_build"])
    profile.update({"fallback_provider": "openai", "fallback_model": "gpt-profile"})
    monkeypatch.setitem(ai._LLM_PROFILES, "gemini_neon_build", profile)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    token = current_vault_secrets.set({})
    try:
        rec = ai._llm_recommendation_for_agent(PM)
    finally:
        current_vault_secrets.reset(token)
    assert rec["fallback_provider"] == "openai"
    assert rec["fallback_model"] == "gpt-profile"
