from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final

from .agent_personas import build_agent_persona_profile
from .agent_registry import AgentDefinition, active_roster
from .studio.roster import STUDIO_MODEL_TIER


def _roster() -> tuple[AgentDefinition, ...]:
    """The live roster: the studio's 38 roles."""
    return active_roster()


# Production status topics every studio role follows.
_PRODUCTION_STATUS_TOPICS: Final[tuple[str, ...]] = (
    "production.status.draft",
    "production.status.brief_locked",
    "production.status.in_production",
    "production.status.in_review",
    "production.status.delivered",
    "production.status.cancelled",
)
_PROVIDERS: Final[frozenset[str]] = frozenset({"openai", "anthropic", "gemini"})
_GEMINI_TIERED_SENTINELS: Final[frozenset[str]] = frozenset(
    {"", "auto", "tiered", "gemini-4-tiered"}
)
_OPENAI_TIERED_SENTINELS: Final[frozenset[str]] = frozenset({"auto", "tiered", "openai-tiered"})
_CLAUDE_TIERED_SENTINELS: Final[frozenset[str]] = frozenset({"auto", "tiered", "claude-tiered"})
_ALL_TIERED_SENTINELS: Final[frozenset[str]] = (
    _GEMINI_TIERED_SENTINELS | _OPENAI_TIERED_SENTINELS | _CLAUDE_TIERED_SENTINELS
)
_LEGACY_GEMINI_TIERED_ALIASES: Final[frozenset[str]] = frozenset(
    {"gemini-4-argon", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash"}
)
_LLM_PROFILES: Final[dict[str, dict[str, Any]]] = {
    "gemini_carbon_deep": {
        "provider": "gemini",
        "model": "gemini-4-carbon",
        "mode": "thinking",
        "thinking_level": "high",
        "fallback_provider": "gemini",
        "fallback_model": "gemini-4-neon",
        "reason": "Gemini 4 Carbon: the deepest reasoning, for creative direction, writing, rights and quality review.",
    },
    "gemini_neon_build": {
        "provider": "gemini",
        "model": "gemini-4-neon",
        "mode": "thinking",
        "thinking_level": "high",
        "fallback_provider": "gemini",
        "fallback_model": "gemini-helium",
        "reason": "Gemini 4 Neon: strong reasoning with room for long answers, for shot planning, design and sound.",
    },
    "gemini_helium_fast": {
        "provider": "gemini",
        "model": "gemini-helium",
        "mode": "thinking",
        "thinking_level": "low",
        "fallback_provider": "gemini",
        "fallback_model": "gemini-4-neon",
        "reason": "Gemini Helium: fast and low cost, for checks, versions, packaging and scheduling.",
    },
    "openai_exec": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "high",
        "reason": "Strong planning over many steps, for shot planning, design and sound.",
    },
    "openai_instant_ops": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "low",
        "reason": ("Quick, low-cost answers for checks, versions, packaging and scheduling."),
    },
    "openai_deep_audit": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "xhigh",
        "reason": "The most careful analysis, for creative direction, writing, rights and quality review.",
    },
}
# Studio roles route by their model tier (studio/roster.py STUDIO_MODEL_TIER).
_STUDIO_GEMINI_PROFILE_BY_TIER: Final[dict[str, str]] = {
    "flagship": "gemini_carbon_deep",
    "advanced": "gemini_neon_build",
    "economy": "gemini_helium_fast",
}
_STUDIO_OPENAI_PROFILE_BY_TIER: Final[dict[str, str]] = {
    "flagship": "openai_deep_audit",
    "advanced": "openai_exec",
    "economy": "openai_instant_ops",
}
# Each role routes by its model tier (studio/roster.py STUDIO_MODEL_TIER).
_GEMINI_AGENT_PROFILE_MAP: Final[dict[str, str]] = {
    agent_id: _STUDIO_GEMINI_PROFILE_BY_TIER[tier] for agent_id, tier in STUDIO_MODEL_TIER.items()
}
_AGENT_LLM_PROFILE_MAP: Final[dict[str, str]] = {
    agent_id: _STUDIO_OPENAI_PROFILE_BY_TIER[tier] for agent_id, tier in STUDIO_MODEL_TIER.items()
}


def _tier_key_for_agent(agent_id: str) -> str:
    """Return canonical role tier ('flagship' | 'advanced' | 'economy') for *agent_id*."""
    return STUDIO_MODEL_TIER.get(str(agent_id or "").strip().upper(), "advanced")


def gemini_tiered_model_for_agent(agent_id: str) -> str:
    """Return the concrete Gemini model assigned to an agent role under tiered routing."""
    tier = _tier_key_for_agent(agent_id)
    if tier == "flagship":
        return "gemini-4-carbon"
    if tier == "economy":
        return "gemini-helium"
    return "gemini-4-neon"


def openai_tiered_model_for_agent(agent_id: str) -> str:
    """Return the concrete OpenAI GPT-6 model assigned to an agent role under tiered routing."""
    tier = _tier_key_for_agent(agent_id)
    if tier == "flagship":
        return "gpt-6.3-astra"
    if tier == "economy":
        return "gpt-6-luna"
    return "gpt-6.2-sol"


def claude_tiered_model_for_agent(agent_id: str) -> str:
    """Return the concrete Anthropic Claude 5 model assigned to an agent role under tiered routing."""
    tier = _tier_key_for_agent(agent_id)
    if tier == "flagship":
        return "claude-fable-5-2"
    if tier == "economy":
        return "claude-haiku-5-5"
    return "claude-opus-5-5"


def tiered_model_for_agent(provider: str, agent_id: str) -> str:
    """Return the concrete role-tiered model for *provider* and *agent_id*."""
    norm = str(provider or "gemini").strip().lower()
    if norm == "openai":
        return openai_tiered_model_for_agent(agent_id)
    if norm == "anthropic":
        return claude_tiered_model_for_agent(agent_id)
    return gemini_tiered_model_for_agent(agent_id)


def _protocols_for_agent(agent: AgentDefinition) -> list[str]:
    if agent.category == "interface":
        return ["alpha", "omega", "rho"]
    if agent.category == "executive":
        return ["alpha", "beta", "delta", "omega", "rho", "sigma"]
    if agent.category == "support":
        return ["omega", "rho", "sigma"]
    if agent.category == "pod_manager":
        return ["alpha", "beta", "delta", "rho"]
    if agent.category == "pod_audit":
        return ["delta", "sigma", "rho"]
    if agent.category == "specialist":
        return ["beta", "delta", "sigma", "rho"]
    return ["rho"]


def _topic_bindings_for_agent(agent: AgentDefinition) -> dict[str, list[str]]:
    consume: set[str] = set(_PRODUCTION_STATUS_TOPICS)
    publish: set[str] = {"agent.heartbeat", "agent.state.changed"}
    if agent.category in {"interface", "executive"}:
        publish.add("production.decision.requested")
    if agent.category == "pod_audit" or agent.short_code in {"CREATIVE_QC", "TECHNICAL_QC"}:
        publish.add("production.review.verdict")
    if agent.category == "specialist":
        publish.add("production.asset.submitted")
    return {
        "publish": sorted(publish),
        "consume": sorted(consume),
    }


def _store_bindings_for_agent(agent: AgentDefinition) -> list[dict[str, Any]]:
    stores: list[dict[str, Any]] = [
        {
            "name": "redis",
            "status": "implemented",
            "usage": ["protocol bus streams", "idempotency and cache primitives"],
        },
        {
            "name": "postgresql",
            "status": "implemented",
            "usage": ["productions, shots, takes and spend", "agent telemetry"],
        },
    ]
    if agent.category in {"specialist", "pod_manager", "pod_audit", "support"}:
        stores.append(
            {
                "name": "object_storage",
                "status": "implemented",
                "usage": ["generated media, masters and provenance manifests"],
            }
        )
    return stores


def _vault() -> dict[str, Any]:
    from .llm_delegation import config

    return dict(config.current_vault_secrets.get() or {})


def _saved_agent_routes(vault: Mapping[str, Any]) -> dict[str, Any]:
    """The models picked per role in Settings, sent as a mapping or as its JSON."""
    routes = vault.get("agent_routes")
    if not isinstance(routes, dict):
        try:
            routes = json.loads(str(vault.get("agent_routes_json") or "{}"))
        except ValueError:
            routes = {}
    return {str(k).upper(): v for k, v in routes.items()} if isinstance(routes, dict) else {}


def _pinned(provider: str, model: str, *, profile: str, reason: str) -> dict[str, Any]:
    """A model a person chose. No fallback: they did not ask for another one."""
    return {
        "provider": provider,
        "model": model,
        "mode": "thinking",
        "thinking_level": "high",
        "profile": profile,
        "rank": "primary",
        "reason": reason,
    }


def _agent_route(agent_id: str, vault: Mapping[str, Any]) -> dict[str, Any] | None:
    """The model picked in Settings for this role alone, if there is one."""
    route = _saved_agent_routes(vault).get(agent_id.upper())
    if not isinstance(route, dict):
        return None
    provider = str(route.get("provider") or "").strip().lower()
    model = str(route.get("model") or "").strip()
    # "Tiered" means: whatever the role's tier gets.
    if (
        provider not in _PROVIDERS
        or model.lower() in _ALL_TIERED_SENTINELS | _LEGACY_GEMINI_TIERED_ALIASES
    ):
        return None
    return _pinned(
        provider,
        model,
        profile="agent_vault_override",
        reason="Operator-selected per-agent model override (Mission Control Settings).",
    )


def _tiered_route(
    agent_id: str, *, provider: str, label: str, effort_key: str, model: str, usual: str, small: str
) -> dict[str, Any]:
    """OpenAI or Claude by the role's tier, falling back within the same provider."""
    return {
        "provider": provider,
        "model": model,
        "mode": "thinking",
        effort_key: "low" if model == small else "high",
        "fallback_provider": provider,
        "fallback_model": small if model == usual else usual,
        "profile": f"{label.lower()}_tiered_{_tier_key_for_agent(agent_id)}",
        "rank": "primary",
        "reason": f"{label} Tiered routing assigned {model} for {agent_id}.",
    }


def _studio_route(agent_id: str, vault: Mapping[str, Any]) -> dict[str, Any] | None:
    """The provider and model picked in Settings for the whole studio, if there is one."""
    provider = str(vault.get("llm_provider") or "").strip().lower()
    model = str(vault.get("llm_model") or "").strip()
    if (
        provider == "gemini"
        and model.lower() in _GEMINI_TIERED_SENTINELS | _LEGACY_GEMINI_TIERED_ALIASES
    ):
        return _profile_route(_GEMINI_AGENT_PROFILE_MAP.get(agent_id, "gemini_neon_build"))
    if provider == "openai" and model.lower() in _OPENAI_TIERED_SENTINELS:
        return _tiered_route(
            agent_id,
            provider="openai",
            label="OpenAI",
            effort_key="reasoning_effort",
            model=openai_tiered_model_for_agent(agent_id),
            usual="gpt-6.2-sol",
            small="gpt-6-luna",
        )
    if provider == "anthropic" and model.lower() in _CLAUDE_TIERED_SENTINELS:
        return _tiered_route(
            agent_id,
            provider="anthropic",
            label="Claude",
            effort_key="thinking_level",
            model=claude_tiered_model_for_agent(agent_id),
            usual="claude-opus-5-5",
            small="claude-haiku-5-5",
        )
    if provider in _PROVIDERS and model:
        return _pinned(
            provider,
            model,
            profile="vault_override",
            reason="Operator-selected primary provider/model (Mission Control Settings).",
        )
    return None


def _profile_route(profile_key: str) -> dict[str, Any]:
    return {**_LLM_PROFILES[profile_key], "profile": profile_key, "rank": "primary"}


def _environment_route(agent_id: str, vault: Mapping[str, Any]) -> dict[str, Any]:
    """By the role's tier, with the provider and model names from the environment.

    Without ``LLM_PROVIDER``, OpenAI is used only when it is the one provider with a key.
    """
    provider = os.getenv("LLM_PROVIDER", "").strip().lower()
    if provider not in {"openai", "gemini"}:
        has_openai = vault.get("openai_api_key") or os.getenv("OPENAI_API_KEY", "").strip()
        has_gemini = vault.get("gemini_api_key") or os.getenv("GEMINI_API_KEY", "").strip()
        provider = "openai" if has_openai and not has_gemini else "gemini"
    if provider == "openai":
        route = _profile_route(_AGENT_LLM_PROFILE_MAP.get(agent_id, "openai_exec"))
        if openai_model := os.getenv("OPENAI_MODEL", "").strip():
            route["model"] = openai_model
    else:
        route = _profile_route(_GEMINI_AGENT_PROFILE_MAP.get(agent_id, "gemini_neon_build"))
        gemini_model = os.getenv("GEMINI_MODEL", "").strip()
        if gemini_model.lower() not in _GEMINI_TIERED_SENTINELS:
            route["model"] = gemini_model
    return route


def _llm_recommendation_for_agent(agent: AgentDefinition) -> dict[str, Any]:
    """The model this role uses: its own pick, then the studio's, then the environment."""
    vault = _vault()
    return (
        _agent_route(agent.agent_id, vault)
        or _studio_route(agent.agent_id, vault)
        or _environment_route(agent.agent_id, vault)
    )


def build_agent_integration_record(agent: AgentDefinition) -> dict[str, Any]:
    topic_bindings = _topic_bindings_for_agent(agent)
    protocols = _protocols_for_agent(agent)
    data_systems = _store_bindings_for_agent(agent)
    llm_recommendation = _llm_recommendation_for_agent(agent)
    return {
        "index": agent.index,
        "agent_id": agent.agent_id,
        "short_code": agent.short_code,
        "name": agent.name,
        "tier": agent.tier,
        "pod": agent.pod,
        "role": agent.role,
        "category": agent.category,
        "specialties": list(agent.specialties),
        "protocols": protocols,
        "protocol_bus": {
            "publish_topics": topic_bindings["publish"],
            "consume_topics": topic_bindings["consume"],
        },
        "data_systems": data_systems,
        "llm_recommendation": llm_recommendation,
        "persona_profile": build_agent_persona_profile(
            agent,
            protocols=protocols,
            llm_recommendation=llm_recommendation,
            data_systems=data_systems,
        ),
    }


def build_agent_integrations_snapshot() -> dict[str, Any]:
    records = [build_agent_integration_record(agent) for agent in _roster()]
    protocols = sorted({protocol for record in records for protocol in record["protocols"]})
    stores = sorted(
        {
            store["name"]
            for record in records
            for store in record["data_systems"]
            if isinstance(store, dict) and isinstance(store.get("name"), str)
        }
    )
    provider_counts: Counter[str] = Counter()
    model_counts: Counter[str] = Counter()
    for record in records:
        recommendation = record.get("llm_recommendation")
        if not isinstance(recommendation, dict):
            continue
        provider = recommendation.get("provider")
        model = recommendation.get("model")
        if isinstance(provider, str) and provider:
            provider_counts[provider] += 1
        if isinstance(model, str) and model:
            model_counts[model] += 1

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "total_agents": len(records),
        "persona_profile_framework": "8-part-v1",
        "persona_profile_sections": [
            "job_role",
            "education_certifications",
            "traits_skills",
            "methods_procedures",
            "tools",
            "master_instruction",
            "protocol",
            "api_configuration",
        ],
        "persona_profile_extensions": [
            "quality_standards",
            "avoid",
            "project_guidance",
            "standards_alignment",
            "evidence_sources",
        ],
        "standards_evidence_last_verified": "2026-03-02",
        "protocols": protocols,
        "data_systems": stores,
        "implemented_data_plane": ["object_storage", "postgresql", "redis"],
        "reserved_data_plane": [],
        "feature_flagged_data_plane": [],
        "planned_data_plane": [],
        "llm_strategy_version": "2026-12-20",
        "llm_provider_counts": dict(sorted(provider_counts.items())),
        "llm_model_counts": dict(sorted(model_counts.items())),
        "agents": records,
    }
