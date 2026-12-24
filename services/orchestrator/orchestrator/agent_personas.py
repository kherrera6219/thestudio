"""Persona profiles and system prompts for the studio roster.

The role-specific content (scope, methods, tools, education, traits and the master
instruction) lives in ``studio/personas.py``. This module assembles it into the persona
profile the Agents page shows and the compact system prompt each model call uses.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .agent_registry import AgentDefinition, active_roster
from .studio import personas as studio_personas
from .studio.project_guidance import role_guidance
from .studio.roster import STUDIO_ROSTER, covered_by

_PROTOCOL_NAMES: dict[str, str] = {
    "alpha": "Directive",
    "beta": "Production",
    "delta": "Audit",
    "sigma": "Knowledge",
    "omega": "User",
    "rho": "Traffic",
}
_PROTOCOL_PURPOSES: dict[str, str] = {
    "alpha": "Direction and task assignment messages.",
    "beta": "Work product submission: scripts, references, shots, audio and cuts.",
    "delta": "Review, rights, safety and quality findings.",
    "sigma": "Style bibles, references and production knowledge.",
    "omega": "The user's brief, questions and status updates.",
    "rho": "Runtime events, spend, rate limits and routing directives.",
}
_PROTOCOL_FORMATS: dict[str, str] = {
    "alpha": "Brief and assignment envelopes.",
    "beta": "Asset payloads with provenance and progress events.",
    "delta": "Pass/fail evidence reports with redo notes.",
    "sigma": "Reference updates and knowledge query responses.",
    "omega": "Natural-language intake and progress updates.",
    "rho": "Operational telemetry and traffic-control broadcasts.",
}

# Cached context every studio role works against.
_CACHE_HINTS: tuple[str, ...] = ("Locked brief", "Style bible")


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _tools_for_agent(
    agent: AgentDefinition,
    *,
    llm_recommendation: dict[str, Any],
    data_systems: list[dict[str, Any]],
) -> list[str]:
    entries = list(studio_personas.studio_persona(agent).tools)
    for store in data_systems:
        name = store.get("name")
        status = store.get("status")
        if isinstance(name, str):
            if isinstance(status, str) and status:
                entries.append(f"{name} ({status})")
            else:
                entries.append(name)

    provider = llm_recommendation.get("provider")
    model = llm_recommendation.get("model")
    if isinstance(provider, str) and provider and isinstance(model, str) and model:
        entries.append(f"Primary model route: {provider}/{model}")
    return _dedupe(entries)


def _default_primary_protocol(agent: AgentDefinition) -> str:
    if agent.category == "interface":
        return "omega"
    if agent.category in {"executive", "pod_manager"}:
        return "alpha"
    if agent.category == "pod_audit":
        return "delta"
    if agent.category == "specialist":
        return "beta"
    return "rho"


def _protocol_profile(agent: AgentDefinition, protocols: list[str]) -> dict[str, Any]:
    normalized = [str(protocol).strip().lower() for protocol in protocols if str(protocol).strip()]
    primary = normalized[0] if normalized else _default_primary_protocol(agent)
    supported = _dedupe(normalized if normalized else [primary])
    return {
        "primary_code": primary.upper(),
        "primary_name": _PROTOCOL_NAMES.get(primary, primary.title()),
        "primary_purpose": _PROTOCOL_PURPOSES.get(primary, "Coordinated inter-agent messaging."),
        "message_format": _PROTOCOL_FORMATS.get(primary, "Structured event envelope."),
        "supported_codes": [protocol.upper() for protocol in supported],
        "supported_names": [
            _PROTOCOL_NAMES.get(protocol, protocol.title()) for protocol in supported
        ],
    }


_PROVIDER_KEY_ENV: dict[str, str] = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


def _api_key_env_var(llm_recommendation: dict[str, Any]) -> str:
    """The environment setting used when the role has no key of its own in the vault."""
    provider = str(llm_recommendation.get("provider", "gemini")).strip().lower()
    return _PROVIDER_KEY_ENV.get(provider, "GEMINI_API_KEY")


def _model_routing(llm_recommendation: dict[str, Any]) -> dict[str, Any]:
    route: dict[str, Any] = {
        "provider": str(llm_recommendation.get("provider", "gemini")),
        "model": str(llm_recommendation.get("model", "gemini-4-neon")),
    }
    mode = llm_recommendation.get("mode")
    if isinstance(mode, str) and mode:
        route["mode"] = mode

    for key in ("reasoning_effort", "thinking_mode", "thinking_budget_tokens", "thinking_level"):
        value = llm_recommendation.get(key)
        if value is not None:
            route[key] = value

    fallback_provider = llm_recommendation.get("fallback_provider")
    fallback_model = llm_recommendation.get("fallback_model")
    if isinstance(fallback_provider, str) and fallback_provider:
        route["fallback_provider"] = fallback_provider
    if isinstance(fallback_model, str) and fallback_model:
        route["fallback_model"] = fallback_model
    return route


def build_agent_persona_profile(
    agent: AgentDefinition,
    *,
    protocols: list[str],
    llm_recommendation: dict[str, Any],
    data_systems: list[dict[str, Any]],
) -> dict[str, Any]:
    persona = studio_personas.studio_persona(agent)
    return {
        "job_role": {
            "title": agent.name,
            "primary_function": agent.role,
            "scope": persona.scope,
        },
        "education_certifications": studio_personas.studio_education(agent),
        "traits_skills": studio_personas.studio_traits(agent),
        "methods_procedures": list(persona.methods),
        "quality_standards": list(persona.standards),
        "avoid": list(persona.avoid),
        "project_guidance": role_guidance(agent.short_code),
        "tools": _tools_for_agent(
            agent,
            llm_recommendation=llm_recommendation,
            data_systems=data_systems,
        ),
        "master_instruction": studio_personas.studio_master_instruction(agent),
        "protocol": _protocol_profile(agent, protocols),
        "api_configuration": {
            "api_key_env_var": _api_key_env_var(llm_recommendation),
            "api_slot_id": f"{agent.agent_id}-API-KEY",
            "context_window_tokens": 1_000_000,
            "cached_content": list(_CACHE_HINTS),
            "model_routing": _model_routing(llm_recommendation),
        },
        # Studio roles follow the studio's content rules (studio/personas.py
        # STUDIO_RULES), not the software security frameworks the factory cited.
        "standards_alignment": [],
        "evidence_sources": [],
    }


def build_agent_system_prompt(agent: AgentDefinition) -> str:
    """The role's whole persona as the system prompt of its model calls.

    Guidance for the kind of production is added to each task prompt instead
    (``studio/project_guidance.py``), so this text is the same on every call and can be
    cached. A role that also does other roles' work carries their craft too.
    """
    persona = studio_personas.studio_persona(agent)
    lines = [
        studio_personas.studio_master_instruction(agent),
        "",
        "Your job: " + agent.role,
        "Your background: " + "; ".join(persona.background),
        "You work from: " + "; ".join(persona.tools),
        *_section("How you are", persona.traits),
        *_section("How you work", persona.methods),
        *_section("What good work looks like", persona.standards),
        *_section("What you avoid", persona.avoid),
    ]
    covered = covered_by(agent.short_code)
    for other in (a for a in STUDIO_ROSTER if a.short_code in covered):
        craft = studio_personas.studio_persona(other)
        lines += _section(
            f"You also do the work of {other.name}",
            (
                craft.scope,
                *craft.methods,
                *craft.standards,
                *(f"Avoid: {item}" for item in craft.avoid),
            ),
        )
    lines += [
        "",
        "The task prompt sets what to do now and the exact answer format. Where it differs from "
        "the above, follow the task prompt.",
        "Return only the schema requested by the user prompt. Do not add markdown.",
    ]
    return "\n".join(lines)


def _section(title: str, items: tuple[str, ...]) -> list[str]:
    return ["", f"{title}:", *(f"- {item}" for item in items)]


@dataclass(frozen=True)
class AgentPersona:
    """The static persona record for one roster role, keyed by ``agent_id``."""

    agent_id: str
    short_code: str
    title: str
    primary_function: str
    scope: str
    master_instruction: str
    primary_protocol: str
    education_certifications: list[str] = field(default_factory=list)
    traits_skills: list[str] = field(default_factory=list)
    methods_procedures: list[str] = field(default_factory=list)
    quality_standards: list[str] = field(default_factory=list)
    avoid: list[str] = field(default_factory=list)
    cache_hints: list[str] = field(default_factory=list)


def build_agent_persona(agent: AgentDefinition) -> AgentPersona:
    """Compose the static ``AgentPersona`` record for a roster role."""
    persona = studio_personas.studio_persona(agent)
    return AgentPersona(
        agent_id=agent.agent_id,
        short_code=agent.short_code,
        title=agent.name,
        primary_function=agent.role,
        scope=persona.scope,
        master_instruction=studio_personas.studio_master_instruction(agent),
        primary_protocol=_protocol_profile(agent, [])["primary_code"],
        education_certifications=studio_personas.studio_education(agent),
        traits_skills=studio_personas.studio_traits(agent),
        methods_procedures=list(persona.methods),
        quality_standards=list(persona.standards),
        avoid=list(persona.avoid),
        cache_hints=list(_CACHE_HINTS),
    )


# One persona per roster role, built from the roster so it can never drift out of
# coverage; tests/services/test_agent_personas_registry.py guards this.
AGENT_PERSONAS: dict[str, AgentPersona] = {
    agent.agent_id: build_agent_persona(agent) for agent in active_roster()
}


def get_agent_persona(agent_id: str) -> AgentPersona | None:
    """Return the persona record for an agent_id, or None."""
    return AGENT_PERSONAS.get(agent_id)
