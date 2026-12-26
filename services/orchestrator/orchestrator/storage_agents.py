"""storage_agents.py — Agent heartbeat upserts and runtime event log."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from . import storage_audit
from .settings import Settings
from .storage_core import (
    _json_to_dict,
    _json_to_list,
    _to_iso,
    get_connection,
    owner_transaction,
)


def upsert_agent_heartbeat(
    settings: Settings,
    agent_id: str,
    state: str,
    queue_depth: int,
    workload_pct: int,
    active_mission_ids: list[str],
    metadata: dict[str, Any],
    last_heartbeat: str | datetime,
) -> dict[str, Any]:
    """Insert or update one agent heartbeat and log a state change with it."""
    beat = {
        "agent_id": agent_id,
        "state": state,
        "queue_depth": queue_depth,
        "workload_pct": workload_pct,
        "active_mission_ids": active_mission_ids,
        "metadata": metadata,
    }
    return save_heartbeats(settings, [beat], last_heartbeat)[0]


def _normalized(beat: dict[str, Any]) -> dict[str, Any]:
    return {
        "agent_id": beat["agent_id"],
        "state": str(beat["state"]).strip().upper() or "IDLE",
        "queue_depth": max(0, int(beat["queue_depth"])),
        "workload_pct": min(100, max(0, int(beat["workload_pct"]))),
        "active_mission_ids": [
            one.strip()
            for one in beat["active_mission_ids"]
            if isinstance(one, str) and one.strip()
        ][:100],
        "metadata": beat["metadata"],
    }


def save_heartbeats(
    settings: Settings, beats: list[dict[str, Any]], at: str | datetime
) -> list[dict[str, Any]]:
    """Write the heartbeats of any number of roles, each at most once, with one statement.

    Every part of it sees the table as it was before, so a role whose state changed gets its
    ``AGENT_STATE_CHANGED`` event together with the heartbeat, or neither is written.
    """
    clean = [_normalized(beat) for beat in beats]
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            WITH beats AS (
                SELECT b.*, h.state AS previous
                FROM jsonb_to_recordset(%(beats)s::jsonb) AS b(
                    agent_id text, state text, queue_depth int, workload_pct int,
                    active_mission_ids jsonb, metadata jsonb)
                LEFT JOIN agent_runtime_heartbeats h USING (agent_id)
            ), changes AS (
                INSERT INTO agent_runtime_events (
                    agent_id, previous_state, new_state, event_type, payload_json, created_at)
                SELECT agent_id, previous, state, 'AGENT_STATE_CHANGED',
                       jsonb_build_object(
                           'queue_depth', queue_depth, 'workload_pct', workload_pct,
                           'active_mission_ids', active_mission_ids, 'metadata', metadata),
                       %(at)s::timestamptz
                FROM beats WHERE previous IS DISTINCT FROM state
            ), saved AS (
                INSERT INTO agent_runtime_heartbeats (
                    agent_id, state, queue_depth, workload_pct, active_mission_ids_json,
                    metadata_json, last_heartbeat, updated_at)
                SELECT agent_id, state, queue_depth, workload_pct, active_mission_ids, metadata,
                       %(at)s::timestamptz, NOW()
                FROM beats ORDER BY agent_id
                ON CONFLICT (agent_id) DO UPDATE SET
                    state = EXCLUDED.state,
                    queue_depth = EXCLUDED.queue_depth,
                    workload_pct = EXCLUDED.workload_pct,
                    active_mission_ids_json = EXCLUDED.active_mission_ids_json,
                    metadata_json = EXCLUDED.metadata_json,
                    last_heartbeat = EXCLUDED.last_heartbeat,
                    updated_at = NOW()
                RETURNING agent_id, last_heartbeat, updated_at
            )
            SELECT s.agent_id, s.last_heartbeat, s.updated_at, b.previous
            FROM saved s JOIN beats b USING (agent_id)
            """,
            {"beats": json.dumps(clean), "at": at},
        )
        saved = {row[0]: row[1:] for row in cur.fetchall()}
    return [
        {
            **beat,
            "last_heartbeat": _to_iso(saved[beat["agent_id"]][0]),
            "updated_at": _to_iso(saved[beat["agent_id"]][1]),
            "previous_state": saved[beat["agent_id"]][2],
            "state_changed": saved[beat["agent_id"]][2] != beat["state"],
        }
        for beat in clean
    ]


def get_agent_heartbeat(settings: Settings, agent_id: str) -> dict[str, Any] | None:
    """Return the latest stored heartbeat for one agent, if present."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    agent_id,
                    state,
                    queue_depth,
                    workload_pct,
                    active_mission_ids_json,
                    metadata_json,
                    last_heartbeat,
                    updated_at
                FROM agent_runtime_heartbeats
                WHERE agent_id = %s
                """,
            (agent_id,),
        )
        row = cur.fetchone()

    if row is None:
        return None
    return {
        "agent_id": row[0],
        "state": str(row[1]),
        "queue_depth": int(row[2]),
        "workload_pct": int(row[3]),
        "active_mission_ids": [
            str(value) for value in _json_to_list(row[4]) if isinstance(value, str)
        ],
        "metadata": _json_to_dict(row[5]),
        "last_heartbeat": _to_iso(row[6]),
        "updated_at": _to_iso(row[7]),
    }


def list_agent_heartbeats(settings: Settings, limit: int) -> list[dict[str, Any]]:
    """Return recent agent heartbeats ordered by heartbeat timestamp."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    agent_id,
                    state,
                    queue_depth,
                    workload_pct,
                    active_mission_ids_json,
                    metadata_json,
                    last_heartbeat,
                    updated_at
                FROM agent_runtime_heartbeats
                ORDER BY last_heartbeat DESC
                LIMIT %s
                """,
            (limit,),
        )
        rows = cur.fetchall()

    return [
        {
            "agent_id": row[0],
            "state": str(row[1]),
            "queue_depth": int(row[2]),
            "workload_pct": int(row[3]),
            "active_mission_ids": [
                str(value) for value in _json_to_list(row[4]) if isinstance(value, str)
            ],
            "metadata": _json_to_dict(row[5]),
            "last_heartbeat": _to_iso(row[6]),
            "updated_at": _to_iso(row[7]),
        }
        for row in rows
    ]


def list_recent_agent_events(settings: Settings, limit: int) -> list[dict[str, Any]]:
    """Return recent agent runtime state-change events."""
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
                SELECT
                    id,
                    agent_id,
                    previous_state,
                    new_state,
                    event_type,
                    payload_json,
                    created_at
                FROM agent_runtime_events
                ORDER BY created_at DESC
                LIMIT %s
                """,
            (limit,),
        )
        rows = cur.fetchall()

    return [
        {
            "event_id": int(row[0]),
            "agent_id": row[1],
            "previous_state": row[2],
            "new_state": row[3],
            "event_type": row[4],
            "payload": _json_to_dict(row[5]),
            "created_at": _to_iso(row[6]),
        }
        for row in rows
    ]


def prune_audit_tables(
    settings: Settings, retention_days: int | None = None
) -> list[dict[str, Any]]:
    """Delete audit rows older than the retention window via prune_audit_tables().

    Runs as the database's owner: the studio's own account may neither delete audit rows
    nor call the function (``database_access.py``).
    Returns one ``{"table_name", "rows_deleted"}`` entry per audit table.
    """
    days = retention_days if retention_days is not None else settings.audit_retention_days
    days = max(1, int(days))
    with owner_transaction(settings) as conn, conn.cursor() as cur:
        cur.execute("SELECT table_name, rows_deleted FROM prune_audit_tables(%s)", (days,))
        rows = cur.fetchall()
        removed = {str(row[0]): int(row[1]) for row in rows if row[1]}
        if removed:
            storage_audit.append(
                cur, "history_pruned", detail={"older_than_days": days, "tables": removed}
            )
    return [{"table_name": str(row[0]), "rows_deleted": int(row[1])} for row in rows]
