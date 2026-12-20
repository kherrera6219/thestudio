"""storage.py — Re-export façade for the orchestrator's shared storage layer.

Domain modules
--------------
storage_core        — DB connection pool, schema bootstrap, JSON helpers, diagnostics
storage_agents      — Agent heartbeats, runtime event log, audit pruning

Studio records have their own modules (``storage_productions``, ``storage_spend``,
``storage_benchmark``), imported directly by the routes that use them.
"""
from __future__ import annotations

from .storage_agents import (
    create_agent_action_event,
    get_agent_heartbeat,
    insert_agent_action_event,
    list_agent_heartbeats,
    list_recent_agent_events,
    prune_audit_tables,
    upsert_agent_heartbeat,
)
from .storage_core import (
    _json_to_dict,
    _json_to_list,
    _to_iso,
    close_connection_pool,
    db_connect,
    ensure_db_schema,
    get_connection,
    get_database_diagnostics,
    init_connection_pool,
)

__all__ = [
    # core
    "db_connect",
    "get_connection",
    "get_database_diagnostics",
    "init_connection_pool",
    "close_connection_pool",
    "ensure_db_schema",
    "_to_iso",
    "_json_to_dict",
    "_json_to_list",
    # agents
    "create_agent_action_event",
    "upsert_agent_heartbeat",
    "get_agent_heartbeat",
    "list_agent_heartbeats",
    "list_recent_agent_events",
    "insert_agent_action_event",
    "prune_audit_tables",
]
