from __future__ import annotations

import logging
import time
from typing import Any

from prometheus_client import REGISTRY, Counter, Gauge, Histogram

LOGGER = logging.getLogger(__name__)


def _get_metric(name: str) -> Any | None:
    """The metric of this name when it is there already, of whatever kind it is."""
    return REGISTRY._names_to_collectors.get(name)


# Using a helper to avoid "Duplicated timeseries" error in tests
REQUEST_COUNTER = _get_metric("orchestrator_http_requests_total") or Counter(
    "orchestrator_http_requests_total",
    "Total HTTP requests served by orchestrator",
    ("method", "path", "status_code"),
)

REQUEST_LATENCY = _get_metric("orchestrator_http_request_duration_seconds") or Histogram(
    "orchestrator_http_request_duration_seconds",
    "HTTP request latency in seconds for orchestrator",
    ("method", "path"),
)

DEPENDENCY_READY = _get_metric("orchestrator_dependency_ready") or Gauge(
    "orchestrator_dependency_ready",
    "Whether Redis and the database answered the last check (1) or not (0)",
    ("dependency",),  # database | redis
)

LLM_FALLBACK_TOTAL = _get_metric("llm_fallback_total") or Counter(
    "llm_fallback_total",
    "Count of silent LLM fallbacks",
    ("agent_id", "reason"),
)

# ---------------------------------------------------------------------------
# Production lifecycle metrics
#
# Status moves are recorded where they are written (storage_productions); the
# heartbeat loop refreshes the active gauge from the database every cycle, so it
# stays right across restarts.
# ---------------------------------------------------------------------------

PRODUCTION_STATUSES = ("draft", "brief_locked", "in_production", "in_review")
_PRODUCTION_OUTCOMES = {"delivered", "cancelled"}

PRODUCTION_TRANSITIONS_TOTAL = _get_metric("studio_production_transitions_total") or Counter(
    "studio_production_transitions_total",
    "Total production status changes",
    ("from_status", "to_status"),
)

PRODUCTION_OUTCOMES_TOTAL = _get_metric("studio_production_outcomes_total") or Counter(
    "studio_production_outcomes_total",
    "Productions that reached a final status",
    ("outcome",),  # delivered | cancelled
)

PRODUCTIONS_ACTIVE = _get_metric("studio_productions_active") or Gauge(
    "studio_productions_active",
    "Open productions by status",
    ("status",),
)

# Unix time of the latest status change. Starts at process start so a restart
# never looks like a long stall to the ProductionStalled alert.
PRODUCTION_LAST_TRANSITION_TIMESTAMP = _get_metric(
    "studio_production_last_transition_timestamp"
) or Gauge(
    "studio_production_last_transition_timestamp",
    "Unix timestamp of the most recent production status change",
)
PRODUCTION_LAST_TRANSITION_TIMESTAMP.set(time.time())


def record_production_transition(*, from_status: str | None, to_status: str) -> None:
    """Count one production status change. Never raises."""
    if not to_status or from_status == to_status:
        return
    try:
        PRODUCTION_TRANSITIONS_TOTAL.labels(
            from_status=from_status or "none", to_status=to_status
        ).inc()
        PRODUCTION_LAST_TRANSITION_TIMESTAMP.set(time.time())
        if to_status in _PRODUCTION_OUTCOMES:
            PRODUCTION_OUTCOMES_TOTAL.labels(outcome=to_status).inc()
    except Exception:
        LOGGER.warning("failed to record production transition metric", exc_info=True)


def set_active_productions(productions: list[dict]) -> None:
    """Set the open-productions gauge from a fresh list. Never raises."""
    try:
        counts = dict.fromkeys(PRODUCTION_STATUSES, 0)
        for production in productions:
            status = str(production.get("status") or "")
            if status in counts:
                counts[status] += 1
        for status, count in counts.items():
            PRODUCTIONS_ACTIVE.labels(status=status).set(count)
    except Exception:
        LOGGER.warning("failed to set the active productions metric", exc_info=True)
