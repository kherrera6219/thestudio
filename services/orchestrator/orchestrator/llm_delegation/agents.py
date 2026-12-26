from __future__ import annotations

import logging
from typing import Any

from .. import sample_mode
from ..agent_integrations import build_agent_integration_record
from ..agent_personas import build_agent_system_prompt
from ..agent_registry import AgentDefinition, find_agent
from .text import _clean_text

LOGGER = logging.getLogger(__name__)

SAMPLE_MODEL = "scripted"

# The role a call falls back to when it names no known agent.
DEFAULT_AGENT_ID = "STUDIO-02-DIRECTOR"


def _system_prompt_for_agent(agent_id: str) -> str | None:
    """Return a persona-grounded system prompt for an agent."""
    normalized_agent_id = _clean_text(agent_id, max_length=32).upper()
    try:
        agent = find_agent(normalized_agent_id)
        if agent is None:
            return None
        return build_agent_system_prompt(agent)
    except Exception:
        LOGGER.warning("failed to build system prompt for %s", normalized_agent_id, exc_info=True)
        return None


def _resolve_agent(agent_id: str | None) -> AgentDefinition:
    agent = find_agent(agent_id) or find_agent(DEFAULT_AGENT_ID)
    assert agent is not None  # the Director is always on the roster
    return agent


def _agent_recommendation(agent_id: str | None) -> dict[str, Any]:
    """The model a role uses; in sample mode, the scripted answers and nothing else."""
    agent = _resolve_agent(agent_id)
    if sample_mode.active():
        return {
            "agent_id": agent.agent_id,
            "provider": sample_mode.SAMPLE,
            "model": SAMPLE_MODEL,
        }
    recommendation = dict(build_agent_integration_record(agent)["llm_recommendation"])
    recommendation["agent_id"] = agent.agent_id
    return recommendation
