from __future__ import annotations

from collections import Counter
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
_GEMINI_TIERED_SENTINELS: Final[frozenset[str]] = frozenset(
    {"", "auto", "tiered", "gemini-4-tiered"}
)
_OPENAI_TIERED_SENTINELS: Final[frozenset[str]] = frozenset(
    {"auto", "tiered", "openai-tiered"}
)
_CLAUDE_TIERED_SENTINELS: Final[frozenset[str]] = frozenset(
    {"auto", "tiered", "claude-tiered"}
)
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
        "reason": "Gemini 4 Carbon — deepest frontier reasoning for executive planning, security, compliance, and QC diagnosis.",
    },
    "gemini_neon_build": {
        "provider": "gemini",
        "model": "gemini-4-neon",
        "mode": "thinking",
        "thinking_level": "high",
        "fallback_provider": "gemini",
        "fallback_model": "gemini-4-hydrogen",
        "reason": "Gemini 4 Neon — balanced coding depth with 65K output ceiling for PM intake, specialists, pod managers, and testing.",
    },
    "gemini_hydrogen_fast": {
        "provider": "gemini",
        "model": "gemini-4-hydrogen",
        "mode": "thinking",
        "thinking_level": "low",
        "fallback_provider": "gemini",
        "fallback_model": "gemini-4-neon",
        "reason": "Gemini 4 Hydrogen — fast, token-efficient model for pod audits, knowledge indexing, VC, deploy, and ops.",
    },
    "gemini_flash_high": {
        "provider": "gemini",
        "model": "gemini-4-neon",
        "mode": "thinking",
        "thinking_level": "high",
        "reason": (
            "Default Neon build profile with high thinking for balanced coding and reasoning."
        ),
    },
    "openai_exec": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "high",
        "reason": "Best fit for deep orchestration and multi-step planning.",
    },
    "openai_instant_ops": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "low",
        "reason": (
            "Stable low-latency profile for high-frequency "
            "operational math and budgeting flows."
        ),
    },
    "openai_codegen": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "xhigh",
        "reason": "Best fit for long-horizon coding and agentic code changes.",
    },
    "openai_deep_audit": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "xhigh",
        "reason": "Highest-quality analysis for policy, security, and correctness audits.",
    },
    "openai_audit": {
        "provider": "openai",
        "model": "gpt-6.1-terrea",
        "mode": "thinking",
        "reasoning_effort": "high",
        "reason": "Strong quality with efficient latency for routine code and quality validation.",
    },
    "gemini_ops_fast": {
        "provider": "gemini",
        "model": "gemini-4-hydrogen",
        "mode": "thinking",
        "thinking_level": "low",
        "fallback_provider": "openai",
        "fallback_model": "gpt-6.1-terrea",
        "reason": "Gemini 4 Hydrogen — best throughput for high-volume operational and routing traffic.",
    },
    "gemini_ops_balanced": {
        "provider": "gemini",
        "model": "gemini-4-hydrogen",
        "mode": "thinking",
        "thinking_level": "medium",
        "fallback_provider": "openai",
        "fallback_model": "gpt-6.1-terrea",
        "reason": "Gemini 4 Hydrogen — fast structured delivery and release coordination.",
    },
    "gemini_stem": {
        "provider": "gemini",
        "model": "gemini-4-neon",
        "mode": "thinking",
        "thinking_level": "high",
        "fallback_provider": "openai",
        "fallback_model": "gpt-6.1-terrea",
        "reason": "Gemini 4 Neon — strong technical and mathematical reasoning with 65K output headroom.",
    },
    "gemini_knowledge": {
        "provider": "gemini",
        "model": "gemini-4-hydrogen",
        "mode": "thinking",
        "thinking_level": "medium",
        "fallback_provider": "openai",
        "fallback_model": "gpt-6.1-terrea",
        "reason": "Gemini 4 Hydrogen — fast 1M-context knowledge indexing, retrieval, and synthesis.",
    },
}
# Studio roles route by their model tier (studio/roster.py STUDIO_MODEL_TIER).
_STUDIO_GEMINI_PROFILE_BY_TIER: Final[dict[str, str]] = {
    "flagship": "gemini_carbon_deep",
    "advanced": "gemini_neon_build",
    "economy": "gemini_hydrogen_fast",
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
    """Return the concrete Gemini 4 model assigned to an agent role under tiered routing."""
    tier = _tier_key_for_agent(agent_id)
    if tier == "flagship":
        return "gemini-4-carbon"
    if tier == "economy":
        return "gemini-4-hydrogen"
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


# Roles that keep references, rights and provenance, and so read the graph store.
_GRAPH_ROLES: Final[frozenset[str]] = frozenset({"ARCHIVIST", "LEGAL", "SAFETY", "VERSION_KEEPER"})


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
    if agent.category in {"specialist", "pod_manager", "pod_audit"} or agent.short_code == "ARCHIVIST":
        stores.append(
            {
                "name": "qdrant",
                "status": "implemented",
                "usage": ["reference and style-bible retrieval"],
            }
        )
    if agent.short_code in _GRAPH_ROLES or agent.category == "pod_audit":
        stores.append(
            {
                "name": "neo4j",
                "status": "feature_flagged",
                "usage": ["character, location and rights relationships"],
            }
        )
    if agent.category in {"specialist", "pod_manager", "pod_audit", "support"}:
        stores.append(
            {
                "name": "object_storage",
                "status": "implemented",
                "usage": ["generated media, masters and provenance manifests"],
            }
        )
    return stores


def _llm_recommendation_for_agent(agent: AgentDefinition) -> dict[str, Any]:
    import json
    import os
    try:
        from .llm_delegation.config import current_vault_secrets
        vault = current_vault_secrets.get() or {}
    except Exception:
        vault = {}

    # Per-agent vault override: explicit operator selection saved on an
    # AGENT-*-API-KEY slot takes precedence over both global ACTIVE-LLM-ROUTE
    # and .env defaults. Tiered sentinel values are ignored so the agent keeps
    # following its role-tiered Gemini 4 default.
    agent_routes: dict[str, Any] = {}
    raw_agent_routes = vault.get("agent_routes")
    if isinstance(raw_agent_routes, dict):
        agent_routes = raw_agent_routes
    else:
        raw_agent_routes_json = vault.get("agent_routes_json")
        if isinstance(raw_agent_routes_json, str) and raw_agent_routes_json.strip():
            try:
                parsed_routes = json.loads(raw_agent_routes_json)
                if isinstance(parsed_routes, dict):
                    agent_routes = parsed_routes
            except ValueError:
                agent_routes = {}

    if agent_routes:
        agent_route = agent_routes.get(agent.agent_id)
        if not isinstance(agent_route, dict):
            upper_id = agent.agent_id.upper()
            for route_key, route_val in agent_routes.items():
                if str(route_key).upper() == upper_id and isinstance(route_val, dict):
                    agent_route = route_val
                    break
        if isinstance(agent_route, dict):
            agent_provider = str(agent_route.get("provider") or "").strip().lower()
            agent_model = str(agent_route.get("model") or "").strip()
            if (
                agent_provider in {"openai", "anthropic", "gemini"}
                and agent_model
                and agent_model.lower() not in _ALL_TIERED_SENTINELS
                and agent_model.lower() not in _LEGACY_GEMINI_TIERED_ALIASES
            ):
                return {
                    "provider": agent_provider,
                    "model": agent_model,
                    "mode": "thinking",
                    "thinking_level": "high",
                    "profile": "agent_vault_override",
                    "rank": "primary",
                    "reason": "Operator-selected per-agent model override (Mission Control Settings).",
                }

    # Vault-path override: the operator's Settings > "Primary LLM Provider"
    # selection (persisted to the ACTIVE-LLM-ROUTE vault slot and forwarded
    # per-mission via mission.metadata["vault"]) takes priority over the
    # .env-only LLM_PROVIDER/OPENAI_MODEL/GEMINI_MODEL/ANTHROPIC_MODEL
    # defaults below. No fallback_provider/fallback_model is set here,
    # matching the existing explicit-LLM_PROVIDER-pin behavior in
    # llm_delegation/providers.py — an operator who explicitly pinned a
    # provider should not silently cascade to a different one on failure.
    vault_provider = str(vault.get("llm_provider") or "").strip().lower()
    vault_model = str(vault.get("llm_model") or "").strip()
    if vault_provider == "gemini" and (
        vault_model.lower() in _GEMINI_TIERED_SENTINELS
        or vault_model.lower() in _LEGACY_GEMINI_TIERED_ALIASES
    ):
        profile_key = _GEMINI_AGENT_PROFILE_MAP.get(agent.agent_id, "gemini_neon_build")
        profile = _LLM_PROFILES.get(profile_key, _LLM_PROFILES["gemini_neon_build"])
        recommendation = dict(profile)
        recommendation["profile"] = profile_key
        recommendation["rank"] = "primary"
        return recommendation
    if vault_provider == "openai" and vault_model.lower() in _OPENAI_TIERED_SENTINELS:
        tier_model = openai_tiered_model_for_agent(agent.agent_id)
        return {
            "provider": "openai",
            "model": tier_model,
            "mode": "thinking",
            "reasoning_effort": "low" if tier_model == "gpt-6-luna" else "high",
            "fallback_provider": "openai",
            "fallback_model": "gpt-6.2-sol" if tier_model != "gpt-6.2-sol" else "gpt-6-luna",
            "profile": f"openai_tiered_{_tier_key_for_agent(agent.agent_id)}",
            "rank": "primary",
            "reason": f"OpenAI Tiered routing assigned {tier_model} for {agent.agent_id}.",
        }
    if vault_provider == "anthropic" and vault_model.lower() in _CLAUDE_TIERED_SENTINELS:
        tier_model = claude_tiered_model_for_agent(agent.agent_id)
        return {
            "provider": "anthropic",
            "model": tier_model,
            "mode": "thinking",
            "thinking_level": "low" if tier_model == "claude-haiku-5-5" else "high",
            "fallback_provider": "anthropic",
            "fallback_model": "claude-opus-5-5" if tier_model != "claude-opus-5-5" else "claude-haiku-5-5",
            "profile": f"claude_tiered_{_tier_key_for_agent(agent.agent_id)}",
            "rank": "primary",
            "reason": f"Claude Tiered routing assigned {tier_model} for {agent.agent_id}.",
        }
    if vault_provider in {"openai", "anthropic", "gemini"} and vault_model:
        return {
            "provider": vault_provider,
            "model": vault_model,
            "mode": "thinking",
            "thinking_level": "high",
            "profile": "vault_override",
            "rank": "primary",
            "reason": "Operator-selected primary provider/model (Mission Control Settings).",
        }

    openai_key = vault.get("openai_api_key") or os.getenv("OPENAI_API_KEY", "").strip()
    gemini_key = vault.get("gemini_api_key") or os.getenv("GEMINI_API_KEY", "").strip()

    llm_provider = os.getenv("LLM_PROVIDER", "").strip().lower()

    if llm_provider == "openai":
        use_openai = True
    elif llm_provider == "gemini":
        use_openai = False
    else:
        if openai_key and not gemini_key:
            use_openai = True
        else:
            use_openai = False

    if use_openai:
        profile_key = _AGENT_LLM_PROFILE_MAP.get(agent.agent_id, "openai_exec")
        if profile_key.startswith("gemini_"):
            mapping = {
                "gemini_carbon_deep": "openai_deep_audit",
                "gemini_neon_build": "openai_codegen",
                "gemini_hydrogen_fast": "openai_instant_ops",
                "gemini_ops_fast": "openai_instant_ops",
                "gemini_ops_balanced": "openai_exec",
                "gemini_stem": "openai_codegen",
                "gemini_knowledge": "openai_deep_audit",
                "gemini_flash_high": "openai_exec",
            }
            profile_key = mapping.get(profile_key, "openai_exec")
    else:
        # Not in OpenAI mode (explicit LLM_PROVIDER=gemini, or auto-detect without
        # an OpenAI-only setup). Resolve each role through the Gemini 4 tiered map
        # (Carbon / Neon / Hydrogen by model tier); unknown agents get Neon.
        profile_key = _GEMINI_AGENT_PROFILE_MAP.get(agent.agent_id) or _AGENT_LLM_PROFILE_MAP.get(
            agent.agent_id, "gemini_neon_build"
        )
        if profile_key.startswith("openai_"):
            profile_key = "gemini_neon_build"

    profile = _LLM_PROFILES.get(profile_key, _LLM_PROFILES["gemini_neon_build"])
    recommendation = dict(profile)
    recommendation["profile"] = profile_key
    recommendation["rank"] = "primary"

    # OPENAI_MODEL overrides the profile's OpenAI model when set. This block used
    # to force gpt-4o whenever the resolved model was the profile default, so the
    # OpenAI route silently ran a much older model than the one Settings offered
    # and .env named — the same class of mismatch as the stale Gemini vault pin.
    # The configured model is now honoured; only an unset/blank value falls back.
    if recommendation.get("provider") == "openai":
        openai_model = os.getenv("OPENAI_MODEL", "").strip()
        if openai_model:
            recommendation["model"] = openai_model

    if recommendation.get("fallback_provider") == "openai":
        openai_model = os.getenv("OPENAI_MODEL", "").strip()
        if openai_model:
            recommendation["fallback_model"] = openai_model

    if recommendation.get("provider") == "gemini":
        gemini_model = os.getenv("GEMINI_MODEL", "").strip()
        if gemini_model and gemini_model.lower() not in _GEMINI_TIERED_SENTINELS:
            recommendation["model"] = gemini_model

    return recommendation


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
        "persona_profile_extensions": ["standards_alignment", "evidence_sources"],
        "standards_evidence_last_verified": "2026-03-02",
        "protocols": protocols,
        "data_systems": stores,
        "implemented_data_plane": ["object_storage", "postgresql", "qdrant", "redis"],
        "reserved_data_plane": [],
        "feature_flagged_data_plane": ["milvus", "neo4j"],
        "planned_data_plane": [],
        "llm_strategy_version": "2026-12-20",
        "llm_provider_counts": dict(sorted(provider_counts.items())),
        "llm_model_counts": dict(sorted(model_counts.items())),
        "agents": records,
    }
