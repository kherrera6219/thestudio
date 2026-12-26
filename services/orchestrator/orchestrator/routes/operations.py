from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from shared_runtime.settings_report import SettingsReport, report

from .. import (
    alerts,
    readiness,
    storage,
    storage_job_views,
    storage_paging,
    storage_productions,
    studio_health,
)
from ..agent_integrations import build_agent_integration_record, build_agent_integrations_snapshot
from ..agent_registry import AgentDefinition, active_roster
from ..auth import AuthContext
from ..heartbeat_service import (
    AGENT_HEARTBEAT_STALE_SECONDS,
    _state_for_agent,
    _workload_for_agent,
    probe_agent_health,
)
from ..models import AlertStateUpdate
from ..protocol_bus_producer import fetch_lane_activity
from ..studio import activity, workload
from ._deps import (
    ADMIN_AUTH_DEP,
    INTERNAL_AUTH_DEP,
    MAINTENANCE_AUTH_DEP,
    MUTATION_AUTH_DEP,
)

LOGGER = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Operations snapshot helpers (moved from main.py)
# ---------------------------------------------------------------------------


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    candidate = value
    if candidate.endswith("Z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _roster() -> tuple[AgentDefinition, ...]:
    """The live roster: the studio's 38 roles."""
    return active_roster()


def _studio_fields(agent: AgentDefinition) -> dict[str, Any]:
    """A studio role's model tier, build status and how its job gets done."""
    from ..studio import roster as studio_roster_module

    if agent.agent_id not in studio_roster_module.STUDIO_ROSTER_BY_ID:
        return {}
    return {
        "model_tier": studio_roster_module.model_tier(agent.agent_id),
        "online": studio_roster_module.is_online(agent.agent_id),
        "online_in_build_pr": studio_roster_module.ONLINE_IN_BUILD_PR[agent.agent_id],
        "runs_as": studio_roster_module.runs_as(agent.agent_id),
        "done_by": studio_roster_module.done_by(agent.agent_id),
    }


def _build_operations_agents_snapshot(
    *,
    generated_at: datetime,
    runtime: Mapping[str, bool | None],
    productions: list[dict[str, Any]],
    agent_heartbeats: list[dict[str, Any]],
    jobs: list[dict[str, Any]] | None = None,
    runs: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Every roster agent with its state and the productions it is working on."""
    work = workload.work_by_role(workload.with_jobs(activity.snapshot(), jobs or []))
    production_backlog = workload.backlog(productions, runs)
    heartbeat_map = {
        str(record.get("agent_id", "")): record
        for record in agent_heartbeats
        if isinstance(record, dict) and str(record.get("agent_id", ""))
    }
    integration_map = {
        record["agent_id"]: record
        for record in (build_agent_integration_record(agent) for agent in _roster())
    }

    agents_payload: list[dict[str, Any]] = []
    for agent in _roster():
        live_record = heartbeat_map.get(agent.agent_id)
        integration_record = integration_map.get(agent.agent_id, {})
        persona_profile = integration_record.get("persona_profile", {})
        heartbeat_age_seconds: int | None = None
        heartbeat_source = "heuristic"
        related_productions = list(work.get(agent.agent_id, []))
        queue_depth = len(related_productions)

        probe = probe_agent_health(agent)
        live_health_probe = bool(probe.get("live_health_probe", False))
        latency_ms = probe.get("latency_ms")
        rss_bytes = probe.get("rss_bytes")

        if live_record is not None:
            heartbeat_source = "live"
            state = str(live_record.get("state", "IDLE")).upper()
            queue_depth = max(0, int(live_record.get("queue_depth", 0)))
            workload_pct = min(100, max(0, int(live_record.get("workload_pct", 0))))
            # The column keeps the name it had in the old project; it holds
            # production ids now.
            live_ids = live_record.get("active_mission_ids", [])
            if isinstance(live_ids, list):
                related_productions = [
                    value for value in (str(item) for item in live_ids) if value
                ][:25]
            metadata = live_record.get("metadata", {})
            if isinstance(metadata, dict):
                if metadata.get("source") == "orchestrator-autofill":
                    live_health_probe = False
                    latency_ms = None
                    rss_bytes = None
                else:
                    if "live_health_probe" in metadata:
                        live_health_probe = bool(metadata["live_health_probe"])
                    if "latency_ms" in metadata:
                        raw_latency = metadata["latency_ms"]
                        latency_ms = float(raw_latency) if raw_latency is not None else None
                    if "rss_bytes" in metadata:
                        raw_rss = metadata["rss_bytes"]
                        rss_bytes = int(raw_rss) if raw_rss is not None else None
            heartbeat_iso = str(live_record.get("last_heartbeat", generated_at.isoformat()))
            heartbeat_dt = _parse_iso_datetime(heartbeat_iso)
            if heartbeat_dt is not None:
                heartbeat_age_seconds = max(0, int((generated_at - heartbeat_dt).total_seconds()))
                if heartbeat_age_seconds > AGENT_HEARTBEAT_STALE_SECONDS:
                    heartbeat_source = "stale"
                    if state not in {"ERROR", "PAUSED"}:
                        state = "PAUSED"
        else:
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
            heartbeat_iso = (generated_at - timedelta(seconds=(agent.index % 9) * 3)).isoformat()
            heartbeat_age_seconds = None

        agents_payload.append(
            {
                "index": agent.index,
                "agent_id": agent.agent_id,
                "short_code": agent.short_code,
                "name": agent.name,
                "tier": agent.tier,
                "pod": agent.pod,
                "role": agent.role,
                "category": agent.category,
                "specialties": list(agent.specialties),
                "state": state,
                "queue_depth": queue_depth,
                "workload_pct": workload_pct,
                "last_heartbeat_iso": heartbeat_iso,
                "active_production_ids": related_productions[:25],
                "runtime_class": agent.runtime_class,
                "heartbeat_source": heartbeat_source,
                "heartbeat_age_seconds": heartbeat_age_seconds,
                "persona_profile": persona_profile if isinstance(persona_profile, dict) else {},
                "live_health_probe": live_health_probe,
                "latency_ms": latency_ms,
                "rss_bytes": rss_bytes,
                **_studio_fields(agent),
            }
        )

    state_counts: dict[str, int] = defaultdict(int)
    tier_counts: dict[str, int] = defaultdict(int)
    pod_counts: dict[str, int] = defaultdict(int)
    for record in agents_payload:
        state_counts[str(record["state"])] += 1
        tier_counts[str(record["tier"])] += 1
        pod_counts[str(record["pod"])] += 1

    return {
        "generated_at": generated_at.isoformat(),
        "total_agents": len(agents_payload),
        "roster": "studio",
        "runtime": runtime,
        "production_backlog": production_backlog,
        "tier_counts": dict(sorted(tier_counts.items())),
        "pod_counts": dict(sorted(pod_counts.items())),
        "state_counts": dict(sorted(state_counts.items())),
        "agents": agents_payload,
    }


async def _list_productions(app: Any) -> list[dict[str, Any]]:
    """Every production, in short; [] if storage cannot answer.

    The summary and alerts feeds must keep working when this lookup fails, so a
    storage error degrades to "none known" instead of a 500.
    """
    try:
        return await asyncio.to_thread(
            storage_productions.list_productions,
            app.state.settings,
            limit=None,
            summary=True,
        )
    except Exception as exc:
        LOGGER.warning("failed to list productions: %s", type(exc).__name__)
        return []


async def _run_states(app: Any) -> dict[str, str]:
    """The newest run of each production; {} if storage cannot answer."""
    try:
        return await asyncio.to_thread(storage_job_views.run_states, app.state.settings)
    except Exception as exc:
        LOGGER.warning("failed to read the runs: %s", type(exc).__name__)
        return {}


@router.get("/internal/operations/summary")
async def get_operations_summary(
    request: Request,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    app = request.app
    readiness.initialize_app_state(app)
    redis_ready, db_ready = await readiness.ensure_runtime_ready(app)
    productions = await _list_productions(app) if db_ready else []
    production_backlog = workload.backlog(productions, await _run_states(app) if db_ready else None)

    protocol_ready = bool(getattr(app.state, "protocol_ready", False))

    # Optional adapter, observability, lane, and DB diagnostics probes run concurrently with bounds
    (
        object_storage_ready,
        jaeger_ready,
        lane_activity,
        db_diagnostics,
    ) = await asyncio.gather(
        readiness.probe_object_storage(app.state.settings),
        readiness.probe_jaeger_ready(),
        readiness.run_bounded_probe(
            "lane_activity",
            partial(fetch_lane_activity, settings=app.state.settings),
            timeout_seconds=3.0,
            default=None,
        ),
        (
            asyncio.to_thread(storage.get_database_diagnostics, app.state.settings)
            if db_ready and hasattr(storage, "get_database_diagnostics")
            else asyncio.sleep(0, result=None)
        ),
    )

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "runtime": {
            "redis_ready": redis_ready,
            "db_ready": db_ready,
            "object_storage_ready": object_storage_ready,
            "jaeger_ready": jaeger_ready,
            "protocol_ready": protocol_ready,
        },
        "production_status_counts": production_backlog["status_counts"],
        "waiting_production_ids": [
            item["production_id"] for item in production_backlog["waiting_on_you"]
        ],
        "lane_activity": lane_activity,
        "database_diagnostics": db_diagnostics,
    }


@router.get("/internal/operations/agents")
async def get_operations_agents(
    request: Request,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    app = request.app
    readiness.initialize_app_state(app)
    redis_ready, db_ready = await readiness.ensure_runtime_ready(app)
    protocol_ready = bool(getattr(app.state, "protocol_ready", False))
    object_storage_ready = await readiness.probe_object_storage(app.state.settings)

    productions: list[dict[str, Any]] = []
    agent_heartbeats: list[dict[str, Any]] = []
    jobs: list[dict[str, Any]] = []
    runtime_error: str | None = None

    if db_ready:
        try:
            productions = await asyncio.to_thread(
                storage_productions.list_productions,
                app.state.settings,
                limit=None,
                summary=True,
            )
            agent_heartbeats = await asyncio.to_thread(
                storage.list_agent_heartbeats,
                app.state.settings,
                500,
            )
            jobs = await asyncio.to_thread(storage_job_views.running_jobs, app.state.settings)
        except Exception:
            # str(exc) on a storage failure carries the driver's message, which
            # for psycopg includes the connection string -- host, port, database
            # and user. This snapshot is served to the operator console, so the
            # console only learns the data is unavailable; the full exception
            # goes to the service log.
            db_ready = False
            runtime_error = "operations data temporarily unavailable"
            LOGGER.exception("operations agents snapshot could not read storage")

    runtime = {
        "redis_ready": redis_ready,
        "db_ready": db_ready,
        "object_storage_ready": object_storage_ready,
        "protocol_ready": protocol_ready,
    }
    snapshot = _build_operations_agents_snapshot(
        generated_at=datetime.now(UTC),
        runtime=runtime,
        productions=productions,
        agent_heartbeats=agent_heartbeats,
        jobs=jobs,
        runs=await _run_states(app) if db_ready else None,
    )
    if runtime_error:
        snapshot["runtime_error"] = runtime_error
    return snapshot


@router.get("/internal/operations/agent-integrations")
async def get_operations_agent_integrations(
    request: Request,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    return build_agent_integrations_snapshot()


@router.get("/internal/operations/settings")
async def get_operations_settings(_: AuthContext = INTERNAL_AUTH_DEP) -> SettingsReport:
    """The environment, settings that can't be used, and the temporary switches."""
    return report("orchestrator")


@router.get("/internal/operations/health")
async def get_operations_health(
    request: Request,
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> dict[str, Any]:
    """How the services, disk, backups, work and spending are. The gateway adds itself."""
    app = request.app
    readiness.initialize_app_state(app)
    redis_ready, db_ready = await readiness.ensure_runtime_ready(app)
    return await studio_health.snapshot(app, redis_ready=redis_ready, db_ready=db_ready)


@router.get("/internal/operations/events")
async def get_operations_events(
    request: Request,
    limit: int = Query(default=200, ge=1, le=1000),
    cursor: str | None = Query(default=None, max_length=400),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> list[dict[str, Any]]:
    """The newest change of each production. The last one's ``cursor`` asks for older ones."""
    app = request.app
    await readiness.ensure_db_ready(app)
    productions: list[dict[str, Any]] = []
    while len(productions) < limit:
        wanted = min(limit - len(productions), storage_productions.MAX_PAGE)
        try:
            page = await asyncio.to_thread(
                storage_productions.list_productions,
                app.state.settings,
                limit=wanted,
                cursor=cursor,
                summary=True,
            )
        except storage_paging.BadCursor as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        productions += page
        if len(page) < wanted:
            break
        cursor = storage_paging.encode(page[-1]["updated_at"], page[-1]["production_id"])
    events = workload.activity_events(productions, limit)
    for event in events:
        event["cursor"] = storage_paging.encode(event["ts"], event["production_id"])
    return events


@router.get("/internal/operations/agent-events")
async def get_operations_agent_events(
    request: Request,
    limit: int = Query(default=200, ge=1, le=1000),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> list[dict[str, Any]]:
    app = request.app
    await readiness.ensure_db_ready(app)
    return await asyncio.to_thread(storage.list_recent_agent_events, app.state.settings, limit)


@router.get("/internal/operations/alerts")
async def get_operations_alerts(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    _: AuthContext = INTERNAL_AUTH_DEP,
) -> list[dict[str, Any]]:
    app = request.app
    readiness.initialize_app_state(app)
    redis_ready, db_ready = await readiness.ensure_runtime_ready(app)
    productions = await _list_productions(app) if db_ready else []
    runs = await _run_states(app) if db_ready else None
    waiting_on_you = workload.backlog(productions, runs)["waiting_on_you"]
    protocol_ready = bool(getattr(app.state, "protocol_ready", False))
    redis_client = getattr(app.state, "redis", None) if redis_ready else None
    ack_states = await alerts.load_acks(redis_client, list(alerts.KNOWN_IDS))
    return alerts.build(
        redis_ready=redis_ready,
        db_ready=db_ready,
        protocol_ready=protocol_ready,
        waiting_on_you=waiting_on_you,
        limit=limit,
        ack_states=ack_states,
    )


@router.post("/internal/operations/alerts/{alert_id}/state")
async def update_operations_alert_state(
    request: Request,
    alert_id: str,
    payload: AlertStateUpdate,
    _: AuthContext = MUTATION_AUTH_DEP,
) -> dict[str, Any]:
    """Persist an operator's acknowledge/resolve action on a synthetic alert.

    These alerts have no incident-record table (see alerts.build) —
    this only silences re-alerting for this alert_id in the operations feed
    until it clears or ALERT_ACK_TTL_SECONDS elapses, whichever comes first.
    """
    app = request.app
    readiness.initialize_app_state(app)
    redis_ready, _db_ready = await readiness.ensure_runtime_ready(app)
    redis_client = getattr(app.state, "redis", None)
    if not redis_ready or redis_client is None:
        raise HTTPException(status_code=503, detail="redis is not available to persist alert state")

    await alerts.save_ack(redis_client, alert_id, payload.state)
    return {"alert_id": alert_id, "state": payload.state}


@router.post("/v1/maintenance/prune-audit")
async def prune_audit(
    request: Request,
    retention_days: int | None = Query(default=None, ge=1, le=3650),
    _: AuthContext = ADMIN_AUTH_DEP,
) -> dict[str, Any]:
    """Delete event records older than the retention window. The activity log stays whole.

    Runs the ``prune_audit_tables()`` SQL function as the database's owner; the studio's
    own account may not delete audit rows.
    ``retention_days`` overrides the configured AUDIT_RETENTION_DAYS for this run.
    """
    app = request.app
    await readiness.ensure_db_ready(app)
    effective_days = retention_days or app.state.settings.audit_retention_days
    results = await asyncio.to_thread(
        storage.prune_audit_tables,
        app.state.settings,
        effective_days,
    )
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "retention_days": effective_days,
        "total_rows_deleted": sum(int(item["rows_deleted"]) for item in results),
        "tables": results,
    }


@router.post("/internal/maintenance/prune-audit")
async def prune_audit_for_gateway(
    request: Request,
    retention_days: int | None = Query(default=None, ge=1, le=3650),
    auth: AuthContext = MAINTENANCE_AUTH_DEP,
) -> dict[str, Any]:
    """The same for the console: the gateway has asked for an administrator."""
    return await prune_audit(request, retention_days, auth)
