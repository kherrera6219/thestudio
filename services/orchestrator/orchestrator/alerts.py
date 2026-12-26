"""What needs a person's attention right now, and what they already saw of it."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from shared_runtime import config

LOGGER = logging.getLogger(__name__)

# Alerts are recomputed fresh from live health signals on every request (see
# build) — there is no incident-record table to persist
# acknowledge/resolve state against. Overlaying a Redis-backed ack, keyed by
# the alert's stable alert_id and expiring after ACK_TTL_SECONDS, lets
# an operator's "Acknowledge"/"Mark Resolved" survive a refresh without
# permanently silencing a still-broken condition forever.
_ACK_PREFIX = "alert:ack"
ACK_TTL_SECONDS = config.integer("ALERT_ACK_TTL_SECONDS")

# Every alert_id build can ever emit — fetched up front so
# an ack made while a condition is transiently absent (e.g. acknowledging a
# consumer-restart blip right as it recovers) still applies if it recurs
# before the TTL expires.
KNOWN_IDS = (
    "runtime-redis-unavailable",
    "runtime-db-unavailable",
    "runtime-protocol-not-ready",
    "productions-waiting-on-you",
)


def _ack_key(alert_id: str) -> str:
    return f"{_ACK_PREFIX}:{alert_id}"


async def load_acks(redis_client: Any, alert_ids: list[str]) -> dict[str, str]:
    if redis_client is None or not alert_ids:
        return {}
    states: dict[str, str] = {}
    for alert_id in alert_ids:
        try:
            raw = await redis_client.get(_ack_key(alert_id))
        except Exception as exc:  # pragma: no cover - defensive, matches idempotency pattern
            LOGGER.warning("failed to read alert ack state for %s: %s", alert_id, exc)
            continue
        if raw:
            states[alert_id] = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
    return states


async def save_ack(redis_client: Any, alert_id: str, state: str) -> None:
    await redis_client.set(
        _ack_key(alert_id),
        state,
        ex=ACK_TTL_SECONDS,
    )


def build(
    *,
    redis_ready: bool,
    db_ready: bool,
    protocol_ready: bool,
    waiting_on_you: list[Mapping[str, Any]] | None = None,
    limit: int,
    ack_states: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    now = datetime.now(UTC).isoformat()

    if not redis_ready:
        alerts.append(
            {
                "alert_id": "runtime-redis-unavailable",
                "severity": "critical",
                "state": "open",
                "title": "Redis unavailable",
                "source": "orchestrator-runtime",
                "created_at": now,
                "recommendation": ("Restore Redis connectivity before starting new productions."),
            }
        )
    if not db_ready:
        alerts.append(
            {
                "alert_id": "runtime-db-unavailable",
                "severity": "critical",
                "state": "open",
                "title": "Postgres unavailable",
                "source": "orchestrator-runtime",
                "created_at": now,
                "recommendation": ("Restore database access before productions can move forward."),
            }
        )
    if not protocol_ready:
        alerts.append(
            {
                "alert_id": "runtime-protocol-not-ready",
                "severity": "high",
                "state": "open",
                "title": "Protocol validator not ready",
                "source": "orchestrator-runtime",
                "created_at": now,
                "recommendation": "Verify protocol/topic definitions and schema loading paths.",
            }
        )
    waiting = list(waiting_on_you or [])
    if waiting:
        # Current state, not a count of past events: the alert names the productions
        # parked on the operator and clears once they move.
        noun = "production is" if len(waiting) == 1 else "productions are"
        since_values = [str(item.get("since") or "") for item in waiting]
        since = min((value for value in since_values if value), default=now)
        alerts.append(
            {
                "alert_id": "productions-waiting-on-you",
                "severity": "medium",
                "state": "open",
                "title": f"{len(waiting)} {noun} waiting on you",
                "source": "production-pipeline",
                "created_at": since,
                "production_ids": [str(item.get("production_id") or "") for item in waiting],
                "recommendation": (
                    "Open each production: a shoot that stopped needs a decision (redo, "
                    "raise the cap, or accept), and a finished cut waits for your screening."
                ),
            }
        )

    if ack_states:
        for alert in alerts:
            acked_state = ack_states.get(alert["alert_id"])
            if acked_state:
                alert["state"] = acked_state

    return alerts[:limit]
