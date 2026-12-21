"""The agent definition type and the live roster: the studio's 38 roles.

theFactory's 43 software agents were removed in build-out PR 10d. The roster itself lives
in ``studio/roster.py``; this module keeps the lookup helpers every caller uses.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AgentDefinition:
    index: int
    agent_id: str
    short_code: str
    name: str
    tier: str
    pod: str
    role: str
    category: str
    specialties: tuple[str, ...] = ()
    # Every studio role runs as in-process model calls with a heartbeat the
    # orchestrator synthesizes.
    runtime_class: str = "synthesized_heartbeat"

    @property
    def pod_assignment(self) -> str:
        """Audit-facing alias for the registry pod assignment."""
        return self.pod

    @property
    def language_keys(self) -> tuple[str, ...]:
        """Audit-facing alias for specialist language keys."""
        return self.specialties


def active_roster() -> tuple[AgentDefinition, ...]:
    """Return the roster that heartbeats, health and the Agents page report on."""
    from .studio.roster import STUDIO_ROSTER  # lazy: studio.roster imports this module

    return STUDIO_ROSTER


def find_agent(agent_id: str | None) -> AgentDefinition | None:
    """Look up a roster role by id (case-insensitive), or return None."""
    key = str(agent_id or "").strip().upper()
    if not key:
        return None
    for agent in active_roster():
        if agent.agent_id == key:
            return agent
    return None
