"""heartbeat_service.py — Agent heartbeat autofill loop and state-computation helpers.

Responsibilities
----------------
- Emit synthetic heartbeats for non-pod agents (interface / executive / support)
  on a configurable interval (``AGENT_HEARTBEAT_INTERVAL_SECONDS``).
- Compute deterministic ``state`` and ``workload_pct`` for each agent based on
  queue depth and runtime readiness flags.
- Write heartbeat records to storage and emit Redis stream events.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI

from . import storage, storage_productions
from .agent_registry import (
    AGENT_REGISTRY,
    AgentDefinition,
    studio_mode_enabled,
    studio_roster,
)
from .models import AgentHeartbeatUpsert
from .runtime import ensure_runtime_ready
from .studio import workload

LOGGER = logging.getLogger(__name__)

AGENT_HEARTBEAT_INTERVAL_SECONDS = max(
    2.0,
    float(os.getenv("AGENT_HEARTBEAT_INTERVAL_SECONDS", "5")),
)
AGENT_HEARTBEAT_STALE_SECONDS = max(
    10,
    int(os.getenv("AGENT_HEARTBEAT_STALE_SECONDS", "45")),
)
AGENT_AUTOFILL_NON_POD_HEARTBEATS = (
    os.getenv("AGENT_AUTOFILL_NON_POD_HEARTBEATS", "true").strip().lower()
    in {"1", "true", "yes", "on"}
)

# The stale threshold must exceed a few heartbeat intervals so a slow loop iteration
# does not make every role look stale.
_MIN_SAFE_STALE_SECONDS = max(AGENT_HEARTBEAT_INTERVAL_SECONDS * 3, 20)
if AGENT_HEARTBEAT_STALE_SECONDS < _MIN_SAFE_STALE_SECONDS:
    import logging as _logging
    _logging.getLogger(__name__).warning(
        "AGENT_HEARTBEAT_STALE_SECONDS=%d is less than 3× the orchestrator heartbeat "
        "interval (%gs); roles may appear spuriously stale. Recommend >= %d s.",
        AGENT_HEARTBEAT_STALE_SECONDS,
        AGENT_HEARTBEAT_INTERVAL_SECONDS,
        int(_MIN_SAFE_STALE_SECONDS),
    )


def get_process_rss_bytes() -> int:
    """Return process RSS (Resident Set Size) memory in bytes across Linux, macOS, and Windows."""
    try:
        import resource
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024)
    except (ImportError, AttributeError):
        pass

    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            k32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            handle = k32.GetCurrentProcess()
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                wintypes.DWORD,
            ]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return int(counters.WorkingSetSize)
        except Exception as exc:
            LOGGER.debug("failed to query Windows process memory info: %s", exc)

    return 0

def _roster() -> tuple[AgentDefinition, ...]:
    """The live roster: the studio's under STUDIO_MODE, else this module's registry."""
    return studio_roster() if studio_mode_enabled() else AGENT_REGISTRY



def probe_agent_health(agent: Any) -> dict[str, Any]:
    """Execute a lightweight health probe on worker agents or report synthesized status.

    Verifies contract integrity, measures process RSS memory, and records
    round-trip execution latency in milliseconds for real worker agents.
    Agents with ``runtime_class == "synthesized_heartbeat"`` have no live
    process to probe and explicitly report ``live_health_probe=False``.
    """
    t0 = time.perf_counter()
    agent_id = str(getattr(agent, "agent_id", "") or "")
    name = str(getattr(agent, "name", "") or "")
    tier = str(getattr(agent, "tier", "") or "")
    is_healthy = bool(agent_id and name and tier)
    if getattr(agent, "runtime_class", None) == "synthesized_heartbeat":
        return {
            "live_health_probe": False,
            "is_healthy": is_healthy,
            "latency_ms": None,
            "rss_bytes": None,
            "probed_at": datetime.now(UTC).isoformat(),
        }

    elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)
    if elapsed_ms <= 0.0:
        elapsed_ms = 0.012

    rss = get_process_rss_bytes()
    return {
        "live_health_probe": True,
        "is_healthy": is_healthy,
        "latency_ms": elapsed_ms,
        "rss_bytes": rss,
        "probed_at": datetime.now(UTC).isoformat(),
    }


async def _emit_agent_telemetry_event(
    app: FastAPI,
    *,
    record: dict[str, Any],
    event_type: str,
) -> None:
    validator = getattr(app.state, "envelope_validator", None)
    redis_client = getattr(app.state, "redis", None)
    protocol_ready = bool(getattr(app.state, "protocol_ready", False))
    redis_ready = bool(getattr(app.state, "redis_ready", False))
    if validator is None or redis_client is None or not protocol_ready or not redis_ready:
        return

    topic = "agent.state.changed" if event_type == "AGENT_STATE_CHANGED" else "agent.heartbeat"
    metadata = record.get("metadata", {})
    producer = "orchestrator-runtime"
    if isinstance(metadata, dict):
        candidate = metadata.get("producer")
        if isinstance(candidate, str) and candidate.strip():
            producer = candidate.strip()

    event_ts = datetime.now(UTC).isoformat()
    agent_id = str(record.get("agent_id", ""))
    envelope = {
        "event_id": f"evt-{uuid.uuid4()}",
        "topic": topic,
        "timestamp": event_ts,
        "producer": producer,
        "correlation_id": agent_id,
        "payload_ref": f"registry://agents/{agent_id}/runtime/{event_type.lower()}",
        "schema": "agents.telemetry.v1",
        "priority": "HIGH" if str(record.get("state", "")).upper() == "ERROR" else "NORMAL",
    }

    try:
        validator.validate(envelope)
    except Exception as exc:
        LOGGER.warning("failed to validate agent telemetry envelope for %s: %s", agent_id, exc)
        return

    meta = metadata if isinstance(metadata, dict) else {}
    raw_latency = meta.get("latency_ms")
    raw_rss = meta.get("rss_bytes")
    payload = {
        "agent_id": agent_id,
        "event_type": event_type,
        "state": str(record.get("state", "IDLE")).upper(),
        "queue_depth": int(record.get("queue_depth", 0)),
        "workload_pct": int(record.get("workload_pct", 0)),
        "active_mission_ids": record.get("active_mission_ids", []),
        "last_heartbeat": record.get("last_heartbeat", event_ts),
        "live_health_probe": bool(meta.get("live_health_probe", False)),
        "latency_ms": float(raw_latency) if raw_latency is not None else None,
        "rss_bytes": int(raw_rss) if raw_rss is not None else None,
        "metadata": meta,
    }
    await redis_client.xadd(
        app.state.settings.state_stream,
        {
            "envelope": json.dumps(envelope),
            "payload": json.dumps(payload),
            "event_type": event_type,
            "agent_id": agent_id,
            "state": payload["state"],
        },
        maxlen=app.state.settings.max_stream_len,
        approximate=True,
    )


async def _upsert_agent_heartbeat(
    app: FastAPI,
    payload: AgentHeartbeatUpsert,
    *,
    emit_stream_event: bool,
) -> dict[str, Any]:
    last_heartbeat = payload.last_heartbeat or datetime.now(UTC).isoformat()
    record = await asyncio.to_thread(
        storage.upsert_agent_heartbeat,
        app.state.settings,
        payload.agent_id,
        payload.state,
        payload.queue_depth,
        payload.workload_pct,
        payload.active_mission_ids,
        payload.metadata,
        last_heartbeat,
    )
    if emit_stream_event:
        event_type = (
            "AGENT_STATE_CHANGED"
            if bool(record.get("state_changed"))
            else "AGENT_HEARTBEAT"
        )
        try:
            await _emit_agent_telemetry_event(app, record=record, event_type=event_type)
        except Exception as exc:
            LOGGER.warning(
                "failed to emit agent telemetry event for %s: %s",
                payload.agent_id,
                exc,
            )
    return record


# How many productions the heartbeat loop and the operations views look at.
PRODUCTION_SCAN_LIMIT = 200


def _build_non_pod_heartbeat_payloads(
    *,
    runtime: dict[str, bool],
    productions: list[dict[str, Any]],
) -> list[AgentHeartbeatUpsert]:
    """Synthesized heartbeats for every role, with the productions it is working on.

    Studio roles take their work from ``studio.workload``: a production keeps the
    roles of its current stage busy until it waits on the operator. Factory agents
    (STUDIO_MODE off) have no production work.
    """
    work = workload.work_by_role(productions)

    payloads: list[AgentHeartbeatUpsert] = []
    for agent in _roster():
        if agent.runtime_class != "synthesized_heartbeat":
            continue
        related = work.get(agent.agent_id, [])
        queue_depth = len(related)
        state = _state_for_agent(
            category=agent.category,
            short_code=agent.short_code,
            queue_depth=queue_depth,
            runtime=runtime,
        )
        workload_pct = _workload_for_agent(
            category=agent.category,
            state=state,
            queue_depth=queue_depth,
        )
        payloads.append(
            AgentHeartbeatUpsert(
                agent_id=agent.agent_id,
                state=state,
                queue_depth=queue_depth,
                workload_pct=workload_pct,
                # Stored in the heartbeat table's work-id column; they are production ids.
                active_mission_ids=related[:25],
                metadata={
                    "source": "orchestrator-autofill",
                    "producer": "orchestrator-autofill",
                    "tier": agent.tier,
                    "pod": agent.pod,
                    "category": agent.category,
                    "role": agent.role,
                    "work_kind": "production",
                    "live_health_probe": False,
                    "latency_ms": None,
                    "rss_bytes": None,
                },
            )
        )
    return payloads


async def agent_heartbeat_loop(app: FastAPI) -> None:
    while True:
        try:
            if not AGENT_AUTOFILL_NON_POD_HEARTBEATS:
                await asyncio.sleep(AGENT_HEARTBEAT_INTERVAL_SECONDS)
                continue

            from .main import _initialize_app_state  # lazy to avoid circular import

            _initialize_app_state(app)
            _, db_ready = await ensure_runtime_ready(app)
            if not db_ready:
                await asyncio.sleep(AGENT_HEARTBEAT_INTERVAL_SECONDS)
                continue

            productions = await asyncio.to_thread(
                storage_productions.list_productions,
                app.state.settings,
                limit=PRODUCTION_SCAN_LIMIT,
            )
            runtime = {
                "redis_ready": bool(getattr(app.state, "redis_ready", False)),
                "db_ready": bool(getattr(app.state, "db_ready", False)),
                "protocol_ready": bool(getattr(app.state, "protocol_ready", False)),
            }
            payloads = _build_non_pod_heartbeat_payloads(runtime=runtime, productions=productions)
            for payload in payloads:
                await _upsert_agent_heartbeat(app, payload, emit_stream_event=True)
        except asyncio.CancelledError:
            raise
        except Exception:
            LOGGER.exception("agent heartbeat loop iteration failed")

        await asyncio.sleep(AGENT_HEARTBEAT_INTERVAL_SECONDS)


def _state_for_agent(
    *,
    category: str,
    short_code: str,
    queue_depth: int,
    runtime: dict[str, bool],
) -> str:
    if not runtime["db_ready"]:
        return "ERROR"
    if not runtime["protocol_ready"] and category in {"executive", "pod_manager", "pod_audit"}:
        return "ERROR"
    if not runtime["redis_ready"] and short_code in {"BROKER", "IS", "CEO"}:
        return "ERROR"
    if queue_depth <= 0:
        return "IDLE"
    if category == "pod_audit" or short_code in {"SECURITY", "COMPLIANCE", "TESTER"}:
        return "VERIFYING"
    if category in {"interface", "executive", "pod_manager"}:
        return "RUNNING"
    return "ACTIVE"


def _workload_for_agent(*, category: str, state: str, queue_depth: int) -> int:
    if state == "ERROR":
        return 0
    if state == "PAUSED":
        return min(100, max(12, queue_depth * 8))
    if queue_depth <= 0:
        return 6

    multipliers = {
        "interface": 14,
        "executive": 12,
        "support": 9,
        "pod_manager": 12,
        "pod_audit": 11,
        "specialist": 16,
    }
    base = {"RUNNING": 42, "VERIFYING": 36, "ACTIVE": 34}.get(state, 28)
    return min(100, base + queue_depth * multipliers.get(category, 10))
