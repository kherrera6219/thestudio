import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

agent_integrations = importlib.import_module("orchestrator.agent_integrations")
agent_personas = importlib.import_module("orchestrator.agent_personas")
agent_registry = importlib.import_module("orchestrator.agent_registry")

AgentDefinition = agent_registry.AgentDefinition


def _agent(**overrides: object) -> AgentDefinition:
    defaults: dict[str, object] = {
        "index": 999,
        "agent_id": "AGENT-99-CUSTOM",
        "short_code": "CUSTOM",
        "name": "Custom Agent",
        "tier": "Custom Tier",
        "pod": "Pod X",
        "role": "Custom role",
        "category": "support",
        "specialties": (),
    }
    defaults.update(overrides)
    return AgentDefinition(**defaults)


@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("interface", "omega"),
        ("executive", "alpha"),
        ("pod_manager", "alpha"),
        ("pod_audit", "delta"),
        ("specialist", "beta"),
        ("support", "rho"),
    ],
)
def test_persona_default_primary_protocol(category: str, expected: str) -> None:
    assert agent_personas._default_primary_protocol(_agent(category=category)) == expected


def test_persona_model_routing_optional_fields() -> None:
    route = agent_personas._model_routing(
        {
            "provider": "anthropic",
            "model": "claude-sonnet-4-6",
            "mode": "thinking",
            "reasoning_effort": "high",
            "thinking_mode": "enabled",
            "thinking_budget_tokens": 8192,
            "thinking_level": "high",
            "fallback_provider": "openai",
            "fallback_model": "gpt-5.5",
        }
    )
    assert route["mode"] == "thinking"
    assert route["reasoning_effort"] == "high"
    assert route["thinking_mode"] == "enabled"
    assert route["thinking_budget_tokens"] == 8192
    assert route["thinking_level"] == "high"
    assert route["fallback_provider"] == "openai"
    assert route["fallback_model"] == "gpt-5.5"


def test_persona_model_routing_omits_mode_when_empty() -> None:
    route = agent_personas._model_routing({"provider": "openai", "model": "gpt-5.5"})
    assert "mode" not in route


def test_llm_recommendation_provider_and_override_branches(monkeypatch) -> None:
    cfg = importlib.import_module("orchestrator.llm_delegation.config")

    # LLM_PROVIDER=openai forces the OpenAI path; a gemini_* profile is mapped to
    # its OpenAI equivalent (gemini_stem -> openai_codegen).
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1")
    monkeypatch.setattr(agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "gemini_stem"})
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["profile"] == "openai_codegen"
    assert rec["provider"] == "openai"
    assert rec["model"] == "gpt-4.1"

    # LLM_PROVIDER=gemini keeps the Gemini path; gemini_ops_fast carries an OpenAI
    # fallback, which picks up the configured OPENAI_MODEL.
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6.1-terrea")
    monkeypatch.setattr(
        agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "gemini_ops_fast"}
    )
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["provider"] == "gemini"
    assert rec["fallback_model"] == "gpt-6.1-terrea"

    # OPENAI_MODEL is honoured rather than second-guessed. This previously
    # forced gpt-4o whenever the resolved model matched the profile default, so
    # the OpenAI route silently ran an older model than Settings offered and
    # .env named.
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5.5")
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["fallback_model"] == "gpt-5.5"

    # An unset OPENAI_MODEL leaves the profile's own model in place.
    monkeypatch.setenv("OPENAI_MODEL", "")
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["fallback_model"] == "gpt-6.1-terrea"

    # No LLM_PROVIDER + an OpenAI key but no Gemini key auto-selects OpenAI.
    monkeypatch.setenv("LLM_PROVIDER", "")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6.1-terrea")
    monkeypatch.setattr(agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "openai_exec"})
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["provider"] == "openai"
    assert rec["model"] == "gpt-6.1-terrea"

    # Auto-detect with a Gemini key present (and no OpenAI key) stays on Gemini.
    monkeypatch.setenv("LLM_PROVIDER", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("GEMINI_API_KEY", "g-test-key")
    monkeypatch.setattr(
        agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "gemini_flash_high"}
    )
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["provider"] == "gemini"

    # Explicit Gemini mode downgrades an OpenAI-pinned profile to Gemini even when
    # an OpenAI key IS configured (regression guard: previously the agent stayed on
    # OpenAI whenever any OpenAI key was present, silently overriding LLM_PROVIDER=gemini).
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-present-but-should-be-ignored")
    monkeypatch.setattr(agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "openai_exec"})
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["profile"] == "gemini_neon_build"
    assert rec["provider"] == "gemini"
    assert rec["model"] == "gemini-4-neon"

    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-argon")
    monkeypatch.setattr(agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "openai_exec"})
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["provider"] == "gemini"
    assert rec["model"] == "gemini-4-argon"

    # Fallback rewrite leaves a non-placeholder OPENAI_MODEL untouched.
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1")
    monkeypatch.setattr(
        agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "gemini_ops_fast"}
    )
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["fallback_model"] == "gpt-4.1"

    # Vault lookup failure is swallowed and falls back to an empty vault.
    class _RaisingVar:
        def get(self):
            raise RuntimeError("vault unavailable")

    monkeypatch.setattr(cfg, "current_vault_secrets", _RaisingVar())
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setattr(agent_integrations, "_AGENT_LLM_PROFILE_MAP", {})
    rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    assert rec["provider"] == "gemini"


def test_llm_recommendation_vault_override_takes_priority_over_env(monkeypatch) -> None:
    # Regression: the Settings > "Primary LLM Provider" vault-path override
    # (mission.metadata["vault"]["llm_provider"/"llm_model"], forwarded via
    # current_vault_secrets) must win over LLM_PROVIDER/OPENAI_MODEL env
    # defaults -- this is the actual mechanism the operations-display API and
    # the real generation call path (llm_delegation.agents._agent_recommendation)
    # both consume.
    cfg = importlib.import_module("orchestrator.llm_delegation.config")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1")
    monkeypatch.setattr(agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "openai_exec"})

    token = cfg.current_vault_secrets.set(
        {"llm_provider": "anthropic", "llm_model": "claude-opus-5-5"}
    )
    try:
        rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    finally:
        cfg.current_vault_secrets.reset(token)

    assert rec["provider"] == "anthropic"
    assert rec["model"] == "claude-opus-5-5"
    assert rec["profile"] == "vault_override"
    assert "fallback_provider" not in rec


def test_llm_recommendation_ignores_incomplete_vault_override(monkeypatch) -> None:
    # A vault override missing either field (or naming an unsupported
    # provider) must not silently take effect -- fall through to the normal
    # env-based resolution instead.
    cfg = importlib.import_module("orchestrator.llm_delegation.config")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setattr(
        agent_integrations, "_AGENT_LLM_PROFILE_MAP", {"AGENT-TEST": "gemini_flash_high"}
    )

    token = cfg.current_vault_secrets.set({"llm_provider": "anthropic", "llm_model": ""})
    try:
        rec = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-TEST"))
    finally:
        cfg.current_vault_secrets.reset(token)

    assert rec["provider"] == "gemini"
    assert rec.get("profile") != "vault_override"


def _role(agent_id: str) -> AgentDefinition:
    agent = agent_registry.find_agent(agent_id)
    assert agent is not None
    return agent


def test_persona_dedupe() -> None:
    assert agent_personas._dedupe(["", "  ", "value", "value"]) == ["value"]


def test_persona_tools_data_system_paths_and_model_route() -> None:
    tools = agent_personas._tools_for_agent(
        _role("STUDIO-16-SHOT-PHOTOREAL"),
        llm_recommendation={"provider": "openai", "model": "gpt-5.5"},
        data_systems=[
            {"name": "redis", "status": "implemented"},
            {"name": "qdrant", "status": ""},
            {"name": None, "status": "planned"},
        ],
    )
    assert "redis (implemented)" in tools
    assert "qdrant" in tools
    assert "Primary model route: openai/gpt-5.5" in tools


def test_persona_tools_without_full_model_route() -> None:
    tools = agent_personas._tools_for_agent(
        _role("STUDIO-29-LINE-PRODUCER"),
        llm_recommendation={"provider": "openai", "model": ""},
        data_systems=[],
    )
    assert all("Primary model route:" not in item for item in tools)


def test_persona_protocol_profile_prefers_the_first_supported_protocol() -> None:
    profile = agent_personas._protocol_profile(_role("STUDIO-01-PRODUCER"), ["Sigma", "rho", ""])
    assert profile["primary_code"] == "SIGMA"
    assert profile["supported_codes"] == ["SIGMA", "RHO"]
    unknown = agent_personas._protocol_profile(_role("STUDIO-01-PRODUCER"), ["zeta"])
    assert unknown["primary_name"] == "Zeta"
    assert unknown["message_format"] == "Structured event envelope."


def test_integration_protocols_topics_and_stores(monkeypatch) -> None:
    assert agent_integrations._protocols_for_agent(_agent(category="unknown")) == ["rho"]
    producer = agent_integrations._topic_bindings_for_agent(_role("STUDIO-01-PRODUCER"))
    assert "production.decision.requested" in producer["publish"]
    assert "production.status.in_review" in producer["consume"]
    reviewer = agent_integrations._topic_bindings_for_agent(_role("STUDIO-10-ART-REVIEWER"))
    assert "production.review.verdict" in reviewer["publish"]
    shot = agent_integrations._topic_bindings_for_agent(_role("STUDIO-16-SHOT-PHOTOREAL"))
    assert "production.asset.submitted" in shot["publish"]

    def _stores(agent_id: str) -> set[str]:
        return {s["name"] for s in agent_integrations._store_bindings_for_agent(_role(agent_id))}

    assert {"qdrant", "object_storage"} <= _stores("STUDIO-16-SHOT-PHOTOREAL")
    assert "neo4j" not in _stores("STUDIO-16-SHOT-PHOTOREAL")
    assert {"qdrant", "neo4j"} <= _stores("STUDIO-32-ARCHIVIST")
    assert _stores("STUDIO-01-PRODUCER") == {"redis", "postgresql"}

    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    llm = agent_integrations._llm_recommendation_for_agent(_agent(agent_id="AGENT-XX-UNKNOWN"))
    assert llm["profile"] == "gemini_neon_build"
    assert llm["model"] == "gemini-4-neon"

    records = [
        {"protocols": ["rho"], "data_systems": [{"name": "redis"}], "llm_recommendation": None},
        {
            "protocols": ["alpha"],
            "data_systems": [{"name": "postgresql"}],
            "llm_recommendation": {"provider": "", "model": ""},
        },
        {
            "protocols": ["beta"],
            "data_systems": [{"name": "qdrant"}],
            "llm_recommendation": {"provider": "openai", "model": "gpt-5.5"},
        },
    ]
    monkeypatch.setattr(
        agent_integrations,
        "_roster",
        lambda: (_agent(agent_id="A"), _agent(agent_id="B"), _agent(agent_id="C")),
    )
    monkeypatch.setattr(
        agent_integrations, "build_agent_integration_record", lambda agent: records.pop(0)
    )
    snapshot = agent_integrations.build_agent_integrations_snapshot()
    assert snapshot["protocols"] == ["alpha", "beta", "rho"]
    assert snapshot["data_systems"] == ["postgresql", "qdrant", "redis"]
    assert snapshot["llm_provider_counts"] == {"openai": 1}
    assert snapshot["llm_model_counts"] == {"gpt-5.5": 1}


def test_gemini_tiered_routing_follows_studio_model_tiers(monkeypatch) -> None:
    cfg = importlib.import_module("orchestrator.llm_delegation.config")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-tiered")
    expected = {"gemini-4-carbon": 8, "gemini-4-hydrogen": 13, "gemini-4-neon": 17}

    snapshot = agent_integrations.build_agent_integrations_snapshot()
    assert snapshot["total_agents"] == 38
    assert snapshot["llm_model_counts"] == expected
    by_id = {r["agent_id"]: r["llm_recommendation"]["model"] for r in snapshot["agents"]}
    assert by_id["STUDIO-02-DIRECTOR"] == "gemini-4-carbon"
    assert by_id["STUDIO-01-PRODUCER"] == "gemini-4-neon"
    assert by_id["STUDIO-29-LINE-PRODUCER"] == "gemini-4-hydrogen"

    token = cfg.current_vault_secrets.set(
        {"llm_provider": "gemini", "llm_model": "gemini-4-tiered"}
    )
    try:
        vault_tiered = agent_integrations.build_agent_integrations_snapshot()
    finally:
        cfg.current_vault_secrets.reset(token)
    assert vault_tiered["llm_model_counts"] == expected

    token = cfg.current_vault_secrets.set(
        {"llm_provider": "gemini", "llm_model": "gemini-4-carbon"}
    )
    try:
        vault_pinned = agent_integrations.build_agent_integrations_snapshot()
    finally:
        cfg.current_vault_secrets.reset(token)
    assert vault_pinned["llm_model_counts"] == {"gemini-4-carbon": 38}
