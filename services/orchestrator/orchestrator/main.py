from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from shared_runtime.errors import ErrorSeverity, FactoryError
from shared_runtime.logging_config import configure_logging

from . import milvus_store, neo4j_store, object_store, qdrant_store, storage
from .agent_registry import (  # noqa: F401  (used by callers via _main)
    AGENT_REGISTRY,
    AgentDefinition,
    normalize_language,
    studio_mode_enabled,
    studio_roster,
)
from .auth import require_roles
from .data_plane_metrics import observe_optional_adapter_mirror_write

# Heartbeat synthesis lives in heartbeat_service. main.py kept its own stale
# copies after the extraction, and the lifespan started *those*, so fixes made
# in heartbeat_service (e.g. synthesized agents not claiming live probes,
# ignoring completion-blocked missions) never ran. Re-exported here because
# routes and tests reach them as orchestrator.main attributes.
from .heartbeat_service import (  # noqa: F401
    AGENT_AUTOFILL_NON_POD_HEARTBEATS,
    AGENT_HEARTBEAT_INTERVAL_SECONDS,
    AGENT_HEARTBEAT_STALE_SECONDS,
    _build_non_pod_heartbeat_payloads,
    _emit_agent_telemetry_event,
    _state_for_agent,
    _upsert_agent_heartbeat,
    _workload_for_agent,
    agent_heartbeat_loop,
)
from .models import AgentHeartbeatUpsert  # noqa: F401
from .orchestrator_metrics import REQUEST_COUNTER, REQUEST_LATENCY
from .protocol import EnvelopeValidator, ProtocolValidationError
from .runtime import ensure_runtime_ready, runtime_self_heal_loop
from .settings import load_settings
from .tracing import configure_tracing, current_trace_id

configure_logging("orchestrator")
LOGGER = logging.getLogger(__name__)

SETTINGS = load_settings()
MUTATION_AUTH = require_roles(SETTINGS, {"mutate", "admin", "worker"})
INTERNAL_AUTH = require_roles(SETTINGS, {"internal", "admin", "worker"})
READ_AUTH = require_roles(SETTINGS, {"read", "mutate", "admin", "worker", "internal"})
MUTATION_AUTH_DEP = Depends(MUTATION_AUTH)
INTERNAL_AUTH_DEP = Depends(INTERNAL_AUTH)
READ_AUTH_DEP = Depends(READ_AUTH)


def _roster() -> tuple[AgentDefinition, ...]:
    """The live roster: the studio's under STUDIO_MODE, else the factory registry."""
    return studio_roster() if studio_mode_enabled() else AGENT_REGISTRY


def _initialize_app_state(app: FastAPI) -> None:
    if getattr(app.state, "settings", None) is None:
        app.state.settings = SETTINGS
    if getattr(app.state, "redis", None) is None:
        app.state.redis = None
    if getattr(app.state, "redis_ready", None) is None:
        app.state.redis_ready = False
    if getattr(app.state, "db_ready", None) is None:
        app.state.db_ready = False
    if getattr(app.state, "self_heal_task", None) is None:
        app.state.self_heal_task = None
    if getattr(app.state, "agent_heartbeat_task", None) is None:
        app.state.agent_heartbeat_task = None
    if getattr(app.state, "protocol_bus_consumer_task", None) is None:
        app.state.protocol_bus_consumer_task = None
    if getattr(app.state, "protocol_bus_consumer", None) is None:
        app.state.protocol_bus_consumer = None
    if getattr(app.state, "startup_lock", None) is None:
        app.state.startup_lock = asyncio.Lock()
    if getattr(app.state, "protocol_ready", None) is None:
        app.state.protocol_ready = False
    if getattr(app.state, "protocol_error", None) is None:
        app.state.protocol_error = None
    if getattr(app.state, "envelope_validator", None) is None:
        app.state.envelope_validator = None

    if not app.state.protocol_ready and app.state.envelope_validator is None:
        try:
            app.state.envelope_validator = EnvelopeValidator.load(app.state.settings)
            app.state.protocol_ready = True
            app.state.protocol_error = None
        except ProtocolValidationError as exc:
            app.state.protocol_ready = False
            app.state.protocol_error = str(exc)
        except Exception as exc:  # pragma: no cover - deployment misconfiguration
            # A malformed/unreadable schema or topics file must not crash the
            # process at import or startup — degrade to not-ready and let the
            # self-heal loop retry so the orchestrator can still serve /health.
            app.state.protocol_ready = False
            app.state.protocol_error = f"{type(exc).__name__}: {exc}"
            LOGGER.error("failed to load envelope validator at startup: %s", exc)



async def _ensure_db_ready(app: FastAPI) -> tuple[bool, bool]:
    _initialize_app_state(app)
    redis_ready, db_ready = await ensure_runtime_ready(app)
    if not db_ready:
        raise HTTPException(status_code=503, detail="orchestrator database is unavailable")
    return redis_ready, db_ready


async def _run_optional_mirror_write(
    *,
    adapter: str,
    artifact: str,
    fn: Any,
    args: tuple[Any, ...],
) -> None:
    started = time.perf_counter()
    success = False
    try:
        await asyncio.to_thread(fn, *args)
        success = True
    finally:
        observe_optional_adapter_mirror_write(
            adapter=adapter,
            artifact=artifact,
            duration_seconds=time.perf_counter() - started,
            success=success,
        )


async def _run_bounded_probe(
    name: str,
    fn: Any,
    *args: Any,
    timeout_seconds: float,
    default: Any = False,
) -> Any:
    bound = max(1.0, float(timeout_seconds or 3.0) + 0.5)
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, *args), timeout=bound)
    except TimeoutError:
        LOGGER.warning("readiness probe %s timed out after %.2fs", name, bound)
        return default
    except Exception as exc:
        LOGGER.debug("readiness probe %s failed: %s", name, exc)
        return default


def _probe_jaeger() -> bool:
    import socket

    try:
        with socket.create_connection(("jaeger", 4318), timeout=0.5):
            return True
    except Exception:
        return False


async def probe_jaeger_ready() -> bool | None:
    if os.getenv("OTEL_TRACING_ENABLED", "true").lower() not in {"1", "true", "yes", "on"}:
        return None
    return bool(
        await _run_bounded_probe("jaeger", _probe_jaeger, timeout_seconds=0.5, default=False)
    )


async def probe_optional_stores(
    settings: Any,
    *,
    only_when_enabled: bool = True,
) -> tuple[bool | None, bool | None, bool | None, bool | None]:
    async def _probe(enabled: bool, name: str, fn: Any, timeout_s: float) -> bool | None:
        if only_when_enabled and not enabled:
            return None
        return bool(
            await _run_bounded_probe(name, fn, settings, timeout_seconds=timeout_s, default=False)
        )

    results = await asyncio.gather(
        _probe(
            bool(getattr(settings, "qdrant_enabled", False)),
            "qdrant",
            qdrant_store.qdrant_ready,
            float(getattr(settings, "qdrant_timeout_seconds", 3.0) or 3.0),
        ),
        _probe(
            bool(getattr(settings, "milvus_enabled", False)),
            "milvus",
            milvus_store.milvus_ready,
            float(getattr(settings, "milvus_timeout_seconds", 3.0) or 3.0),
        ),
        _probe(
            bool(getattr(settings, "neo4j_enabled", False)),
            "neo4j",
            neo4j_store.neo4j_ready,
            float(getattr(settings, "neo4j_timeout_seconds", 3.0) or 3.0),
        ),
        _probe(
            bool(getattr(settings, "object_storage_enabled", False)),
            "object_storage",
            object_store.object_storage_ready,
            float(getattr(settings, "object_storage_timeout_seconds", 5.0) or 5.0),
        ),
    )
    return results[0], results[1], results[2], results[3]


# Agent identity the orchestrator uses when subscribing to the Protocol Bus.
# AGENT-03-BROKER is the message-broker agent in the registry — the natural
# orchestrator-side consumer identity for the typed protocol lanes.
ORCHESTRATOR_BUS_AGENT_ID = "AGENT-03-BROKER"


async def _handle_rho_traffic_control(message: dict[str, Any]) -> None:
    """Rho lane handler: apply AGENT-03-BROKER rate-limit/throttle directives."""
    from .broker_throttle import record_rho_throttle  # noqa: PLC0415

    payload = message.get("payload") if isinstance(message.get("payload"), dict) else {}
    action = str(payload.get("rate_limit_action") or "").strip()
    target = str(payload.get("agent_target") or "global").strip() or "global"
    meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
    if not action:
        LOGGER.debug("Rho traffic-control message without rate_limit_action; ignoring")
        return
    result = record_rho_throttle(
        rate_limit_action=action,
        agent_target=target,
        metadata=meta,
    )
    LOGGER.info(
        "Rho traffic-control consumed: target=%s action=%s active=%s max_workers=%s",
        target,
        action,
        result.get("active"),
        result.get("max_workers"),
    )


async def protocol_bus_consumer_loop(app: FastAPI) -> None:
    """Run the Protocol Bus consumer, restarting it if the Redis client rotates.

    Subscribes the orchestrator to the Rho (traffic-control throttling) lane. The consumer is
    resilient: it waits for the async Redis client to be ready and restarts on
    transient failures without crashing the lifespan.
    """
    from .protocol_bus_consumer import ProtocolBusConsumer  # noqa: PLC0415

    settings = app.state.settings
    if not getattr(settings, "protocol_bus_consumer_enabled", True):
        LOGGER.info("Protocol Bus consumer disabled via PROTOCOL_BUS_CONSUMER_ENABLED")
        return

    handlers = {
        # Rho activates AGENT-03-BROKER concurrency backoff on HTTP 429 bursts.
        "rho": _handle_rho_traffic_control,
    }

    while True:
        try:
            redis_ready, _ = await ensure_runtime_ready(app)
            redis_client = getattr(app.state, "redis", None)
            if not redis_ready or redis_client is None:
                await asyncio.sleep(2.0)
                continue

            consumer = ProtocolBusConsumer(
                redis_client=redis_client,
                agent_id=ORCHESTRATOR_BUS_AGENT_ID,
                handlers=handlers,
                # XREAD is the proven live path; consumer groups remain available.
                use_consumer_group=False,
                consumer_group="protocol-bus-orchestrator",
                consumer_name=ORCHESTRATOR_BUS_AGENT_ID,
            )
            app.state.protocol_bus_consumer = consumer
            await consumer.start()
            # start() only returns when the consumer stops (e.g. all lanes
            # errored out); loop back to re-establish after a short pause.
            await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            consumer = getattr(app.state, "protocol_bus_consumer", None)
            if consumer is not None:
                consumer.stop()
            raise
        except Exception:
            LOGGER.exception("protocol bus consumer loop iteration failed")
            await asyncio.sleep(2.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=20))
    _initialize_app_state(app)

    try:
        storage.init_connection_pool(app.state.settings)
    except Exception:
        # Fail open: if the pool cannot be created at boot (dependency missing
        # or DB unreachable), readiness stays false via ensure_runtime_ready and
        # the self-heal loop retries. Storage calls surface the error lazily.
        LOGGER.warning("connection pool initialization failed at startup", exc_info=True)

    try:
        await ensure_runtime_ready(app)
    except Exception:
        # ensure_runtime_ready is internally fail-open, but never let a startup
        # readiness probe crash the lifespan — the self-heal loop retries.
        LOGGER.warning("initial ensure_runtime_ready failed at startup", exc_info=True)

    try:
        from .llm_delegation.health import run_provider_preflight

        app.state.provider_preflight = await run_provider_preflight(app.state.settings)
    except Exception:
        LOGGER.warning("initial provider preflight probe failed at startup", exc_info=True)

    # Load versioned prompt assets into registry. Non-fatal: a missing or
    # malformed prompt-assets directory must degrade (no prompts registered)
    # rather than crash startup.
    from .prompt_registry import load_prompt_assets  # noqa: PLC0415
    try:
        await asyncio.to_thread(load_prompt_assets)
    except Exception:
        LOGGER.warning("prompt asset loading failed at startup", exc_info=True)

    app.state.self_heal_task = asyncio.create_task(runtime_self_heal_loop(app))
    app.state.agent_heartbeat_task = asyncio.create_task(agent_heartbeat_loop(app))
    app.state.protocol_bus_consumer_task = asyncio.create_task(
        protocol_bus_consumer_loop(app)
    )

    yield

    agent_heartbeat_task = getattr(app.state, "agent_heartbeat_task", None)
    if agent_heartbeat_task is not None:
        agent_heartbeat_task.cancel()
        with suppress(asyncio.CancelledError):
            await agent_heartbeat_task

    protocol_bus_consumer_task = getattr(app.state, "protocol_bus_consumer_task", None)
    if protocol_bus_consumer_task is not None:
        protocol_bus_consumer_task.cancel()
        with suppress(asyncio.CancelledError):
            await protocol_bus_consumer_task

    self_heal_task = getattr(app.state, "self_heal_task", None)
    if self_heal_task is not None:
        self_heal_task.cancel()
        with suppress(asyncio.CancelledError):
            await self_heal_task

    if app.state.redis is not None:
        aclose = getattr(app.state.redis, "aclose", None)
        if callable(aclose):
            await aclose()
        else:
            await app.state.redis.close()

    storage.close_connection_pool()


app = FastAPI(title="theStudio Orchestrator", version="0.3.0", lifespan=lifespan)
configure_tracing(app, service_name="orchestrator")
_initialize_app_state(app)


# Map standard-error severities to HTTP status codes (Local-First Error Handling Standard).
_SEVERITY_STATUS = {
    ErrorSeverity.INFO: 200,
    ErrorSeverity.WARNING: 400,
    ErrorSeverity.RECOVERABLE: 400,
    ErrorSeverity.CRITICAL: 500,
    ErrorSeverity.FATAL: 500,
}


@app.exception_handler(FactoryError)
async def _factory_error_handler(request: Request, exc: FactoryError) -> JSONResponse:
    """Render a FactoryError as the secret-free user payload; log the full object.

    The user payload ({user_message, recovery_action, error_code}) is what Mission
    Control's parseError() upgrades into the four-line standard display. The full
    standard object (with developer_message) goes to structured logs only.
    """
    if exc.correlation_id is None:
        exc.correlation_id = _request_correlation_id(request)
    LOGGER.warning("FactoryError %s: %s", exc.error_code, exc.to_dict())
    status = _SEVERITY_STATUS.get(exc.severity, 500)
    return JSONResponse(status_code=status, content={"detail": exc.to_user_payload()})


def _request_correlation_id(request) -> str:
    header = (
        request.headers.get("x-request-id")
        or request.headers.get("x-correlation-id")
        or ""
    ).strip()
    if header:
        return header[:128]
    return uuid.uuid4().hex


@app.middleware("http")
async def _request_metrics(request, call_next):
    started = time.perf_counter()
    method = request.method
    status_code = "500"
    correlation_id = _request_correlation_id(request)
    request.state.correlation_id = correlation_id
    response: Response | None = None
    try:
        response = await call_next(request)
        status_code = str(response.status_code)
        return response
    finally:
        route = request.scope.get("route")
        path = route.path if route is not None else request.url.path
        REQUEST_COUNTER.labels(method=method, path=path, status_code=status_code).inc()
        REQUEST_LATENCY.labels(method=method, path=path).observe(time.perf_counter() - started)
        if response is not None:
            response.headers["X-Correlation-Id"] = correlation_id
            trace_id = current_trace_id()
            if trace_id:
                response.headers["X-Trace-Id"] = trace_id


@app.get("/health")
async def health() -> dict[str, Any]:
    _initialize_app_state(app)
    redis_ready, db_ready = await ensure_runtime_ready(app)
    redis_client = getattr(app.state, "redis", None)
    agent_heartbeat_task = getattr(app.state, "agent_heartbeat_task", None)

    redis_healthy = False
    if redis_ready and redis_client is not None:
        try:
            redis_healthy = bool(await redis_client.ping())
        except Exception:
            redis_ready = False
            redis_healthy = False

    (qdrant_ready, milvus_ready, neo4j_ready, object_storage_ready), jaeger_ready = (
        await asyncio.gather(
            probe_optional_stores(app.state.settings, only_when_enabled=True),
            probe_jaeger_ready(),
        )
    )

    # Cross-reference the active roster against recent heartbeats so missing agents
    # are visible at the /health endpoint rather than only surfacing when a production stalls.
    agents_with_heartbeat: list[str] = []
    agents_missing_heartbeat: list[str] = []
    if db_ready:
        try:
            heartbeats = await asyncio.to_thread(
                storage.list_agent_heartbeats, app.state.settings, limit=200
            )
            live_ids = {
                str(h.get("agent_id", "")) for h in heartbeats if isinstance(h, dict)
            }
            for _agent in _roster():
                if _agent.agent_id in live_ids:
                    agents_with_heartbeat.append(_agent.agent_id)
                else:
                    agents_missing_heartbeat.append(_agent.agent_id)
            if agents_missing_heartbeat:
                LOGGER.debug(
                    "health check: %d/%d agents have no recent heartbeat: %s",
                    len(agents_missing_heartbeat),
                    len(_roster()),
                    agents_missing_heartbeat[:10],
                )
        except Exception as exc:
            LOGGER.debug("health check: agent heartbeat query failed: %s", exc)

    from .llm_delegation.health import get_provider_preflight_status

    return {
        "ok": True,
        "service": "orchestrator",
        "redis_healthy": redis_healthy,
        "db_ready": db_ready,
        "qdrant_ready": qdrant_ready,
        "milvus_ready": milvus_ready,
        "neo4j_ready": neo4j_ready,
        "neo4j_url": app.state.settings.neo4j_url if app.state.settings.neo4j_enabled else None,
        "object_storage_ready": object_storage_ready,
        # Reachability and compliance capability are separate facts: the bucket can
        # be perfectly reachable and still be unable to hold a legal hold, in which
        # case every failed-audit artifact is refused. Reported alongside rather
        # than folded into object_storage_ready so neither masks the other.
        "object_storage_object_lock_ready": object_store.object_lock_ready(app.state.settings),
        "object_storage_endpoint": app.state.settings.object_storage_endpoint if app.state.settings.object_storage_enabled else None,
        "jaeger_ready": jaeger_ready,
        "agent_heartbeat_task_running": bool(
            agent_heartbeat_task is not None and not agent_heartbeat_task.done()
        ),
        "protocol_ready": bool(getattr(app.state, "protocol_ready", False)),
        "protocol_error": getattr(app.state, "protocol_error", None),
        "provider_preflight": get_provider_preflight_status(),
        "agents_total": len(_roster()),
        "agents_with_heartbeat": len(agents_with_heartbeat),
        "agents_missing_heartbeat": len(agents_missing_heartbeat),
        "agents_missing_ids": agents_missing_heartbeat if agents_missing_heartbeat else None,
    }


@app.get("/livez")
async def livez() -> dict[str, Any]:
    """Liveness probe — returns 200 as soon as the process can serve a request.

    This is the signal the Docker healthcheck and the ``depends_on`` chain gate
    on. Unlike ``/health`` — which additionally issues live readiness probes to
    the optional backends (Qdrant/Milvus/Neo4j/object storage) plus several DB
    queries, making it slow under cold-start contention and prone to exceeding
    the healthcheck timeout — ``/livez`` performs no blocking probes. It only
    reflects cached core-dependency state. ``/health`` and ``/readyz`` keep their
    full payloads; ``/readyz`` remains the strict readiness signal that gates on
    optional-backend reachability.
    """
    _initialize_app_state(app)
    return {
        "ok": True,
        "service": "orchestrator",
        "live": True,
        "db_ready": bool(getattr(app.state, "db_ready", False)),
        "redis_ready": bool(getattr(app.state, "redis_ready", False)),
    }


@app.get("/readyz")
async def readyz() -> dict[str, Any]:
    _initialize_app_state(app)
    redis_ready, db_ready = await ensure_runtime_ready(app)
    qdrant_ready, milvus_ready, neo4j_ready, object_storage_ready = await probe_optional_stores(
        app.state.settings, only_when_enabled=True
    )
    from .llm_delegation.health import get_provider_preflight_status

    protocol_ready = bool(getattr(app.state, "protocol_ready", False))
    provider_preflight = get_provider_preflight_status()
    provider_preflight_ready = bool(provider_preflight.get("any_provider_ready", False))
    provider_preflight_required = bool(
        getattr(app.state.settings, "provider_preflight_required", False)
    )
    ready = redis_ready and db_ready and protocol_ready
    if provider_preflight_required:
        ready = ready and provider_preflight_ready
    if app.state.settings.qdrant_enabled:
        ready = ready and bool(qdrant_ready)
    if app.state.settings.milvus_enabled:
        ready = ready and bool(milvus_ready)
    if app.state.settings.neo4j_enabled:
        ready = ready and bool(neo4j_ready)
    if app.state.settings.object_storage_enabled:
        ready = ready and bool(object_storage_ready)
    if not ready:
        raise HTTPException(
            status_code=503,
            detail={
                "ready": False,
                "service": "orchestrator",
                "redis_ready": redis_ready,
                "db_ready": db_ready,
                "qdrant_ready": qdrant_ready,
                "milvus_ready": milvus_ready,
                "neo4j_ready": neo4j_ready,
                "object_storage_ready": object_storage_ready,
                "protocol_ready": protocol_ready,
                "provider_preflight_ready": provider_preflight_ready,
                "provider_preflight_required": provider_preflight_required,
                "provider_preflight": provider_preflight,
            },
        )

    return {
        "ready": True,
        "service": "orchestrator",
        "redis_ready": redis_ready,
        "db_ready": db_ready,
        "qdrant_ready": qdrant_ready,
        "milvus_ready": milvus_ready,
        "neo4j_ready": neo4j_ready,
        "object_storage_ready": object_storage_ready,
        # Deliberately not folded into `ready` above: a bucket without Object Lock
        # is a compliance misconfiguration, not an unhealthy process, and taking
        # the orchestrator out of rotation for it would be a worse outage than the
        # one it reports. Visible here, plus an ERROR log and a Prometheus gauge.
        "object_storage_object_lock_ready": object_store.object_lock_ready(app.state.settings),
        "protocol_ready": protocol_ready,
        "provider_preflight_ready": provider_preflight_ready,
        "provider_preflight_required": provider_preflight_required,
        "provider_preflight": provider_preflight,
    }


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


from .routes.internal import router as internal_router  # noqa: E402
from .routes.operations import router as operations_router  # noqa: E402
from .routes.productions import router as productions_router  # noqa: E402

app.include_router(internal_router)
app.include_router(operations_router)
app.include_router(productions_router)
