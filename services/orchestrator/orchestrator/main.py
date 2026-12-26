from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from shared_runtime import api_answers, api_error_answers, api_errors, config, recent_errors
from shared_runtime.api_error_answers import ApiProblem
from shared_runtime.api_models import internal_operation
from shared_runtime.body_limit import BodyLimitMiddleware
from shared_runtime.cut_off import CutOffMiddleware
from shared_runtime.errors import ErrorSeverity, FactoryError
from shared_runtime.logging_config import audit_log, configure_logging
from shared_runtime.reference import ReferenceMiddleware
from shared_runtime.version import VERSION

from . import idempotency, job_keeper, object_store, storage, studio_maintenance, work_pools
from .agent_registry import AgentDefinition, active_roster
from .auth import AuthContext, require_roles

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
from .runtime import ensure_runtime_ready, redis_answers, runtime_self_heal_loop
from .settings import load_settings
from .storage_core import (
    DatabaseFailure,
    UnstorableText,
    is_passing_failure,
    is_unstorable_text,
)
from .storage_spend import SpendRefused
from .tracing import configure_tracing, current_trace_id

configure_logging("orchestrator")
config.check_at_start("orchestrator")
LOGGER = logging.getLogger(__name__)

SETTINGS = load_settings()
MUTATION_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"mutate", "admin", "worker"}
)
INTERNAL_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"internal", "admin", "worker"}
)
READ_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"read", "mutate", "admin", "worker", "internal"}
)
# Backups, restores and diagnostics: the gateway, which asked for an administrator, or one.
MAINTENANCE_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(
    SETTINGS, {"maintenance", "admin"}
)
ADMIN_AUTH: Callable[..., Awaitable[AuthContext]] = require_roles(SETTINGS, {"admin"})
MUTATION_AUTH_DEP: Any = Depends(MUTATION_AUTH)
INTERNAL_AUTH_DEP: Any = Depends(INTERNAL_AUTH)
READ_AUTH_DEP: Any = Depends(READ_AUTH)


def _roster() -> tuple[AgentDefinition, ...]:
    """The live roster: the studio's 38 roles."""
    return active_roster()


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


DATABASE_AWAY = "The studio's database is not answering. Try again shortly."
DATABASE_AWAY_WHILE_SAVING = (
    "The studio's database stopped answering, so this may not have been saved. "
    "Check what is there, then try again shortly."
)
DATABASE_RETRY_AFTER = "5"  # seconds; an outage shows, and clears, within about that


async def _ensure_db_ready(app: FastAPI) -> tuple[bool, bool]:
    _initialize_app_state(app)
    redis_ready, db_ready = await ensure_runtime_ready(app)
    if not db_ready:
        message = getattr(app.state, "db_message", None)
        raise ApiProblem(
            503,
            message or DATABASE_AWAY,
            code="database_unavailable",
            headers={"Retry-After": DATABASE_RETRY_AFTER},
        )
    return redis_ready, db_ready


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
    if not config.flag("OTEL_TRACING_ENABLED"):
        return None
    return bool(
        await _run_bounded_probe("jaeger", _probe_jaeger, timeout_seconds=0.5, default=False)
    )


async def probe_object_storage(settings: Any) -> bool | None:
    """Whether the media store answers; None when it is switched off."""
    if not getattr(settings, "object_storage_enabled", False):
        return None
    return bool(
        await _run_bounded_probe(
            "object_storage",
            object_store.object_storage_ready,
            settings,
            timeout_seconds=float(getattr(settings, "object_storage_timeout_seconds", 5.0) or 5.0),
            default=False,
        )
    )


# Agent identity the orchestrator uses when subscribing to the Protocol Bus.
# AGENT-03-BROKER is the message-broker agent in the registry — the natural
# orchestrator-side consumer identity for the typed protocol lanes.
ORCHESTRATOR_BUS_AGENT_ID = "AGENT-03-BROKER"


async def _handle_rho_traffic_control(message: dict[str, Any]) -> None:
    """Note a rate limit another part of the studio ran into.

    Whoever makes a call waits and tries again itself (``llm_delegation.transport``), so
    there is nothing to slow down here.
    """
    payload = message.get("payload")
    if isinstance(payload, dict) and payload.get("rate_limit_action"):
        LOGGER.info(
            "rate limit reported: role=%s action=%s",
            payload.get("agent_target") or "unknown",
            payload["rate_limit_action"],
        )


async def protocol_bus_consumer_loop(app: FastAPI) -> None:
    """Run the Protocol Bus consumer, restarting it if the Redis client rotates.

    Subscribes the orchestrator to the Rho (rate limit) lane. The consumer is
    resilient: it waits for the async Redis client to be ready and restarts on
    transient failures without crashing the lifespan.
    """
    from .protocol_bus_consumer import Handler, ProtocolBusConsumer

    settings = app.state.settings
    if not getattr(settings, "protocol_bus_consumer_enabled", True):
        LOGGER.info("Protocol Bus consumer disabled via PROTOCOL_BUS_CONSUMER_ENABLED")
        return

    handlers: dict[str, Handler] = {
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
            running = getattr(app.state, "protocol_bus_consumer", None)
            if running is not None:
                running.stop()
            raise
        except Exception:
            LOGGER.exception("protocol bus consumer loop iteration failed")
            await asyncio.sleep(2.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    work_pools.install(asyncio.get_running_loop())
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
    from .prompt_registry import load_prompt_assets

    try:
        await asyncio.to_thread(load_prompt_assets)
    except Exception:
        LOGGER.warning("prompt asset loading failed at startup", exc_info=True)

    app.state.self_heal_task = asyncio.create_task(runtime_self_heal_loop(app))
    app.state.agent_heartbeat_task = asyncio.create_task(agent_heartbeat_loop(app))
    app.state.protocol_bus_consumer_task = asyncio.create_task(protocol_bus_consumer_loop(app))
    jobs = job_keeper.keeper(app)
    job_task = asyncio.create_task(jobs.run())
    job_keeper.drain_on_sigterm(app)
    upkeep_task = asyncio.create_task(studio_maintenance.loop(app))

    yield

    upkeep_task.cancel()
    with suppress(asyncio.CancelledError):
        await upkeep_task

    # Running work ends first: it still needs everything below. After SIGTERM this has
    # happened already; Ctrl-C in development gives no grace time.
    await jobs.drain(0)
    job_task.cancel()
    with suppress(asyncio.CancelledError):
        await job_task
    app.state.job_keeper = None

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


app = FastAPI(title="theStudio Orchestrator", version=VERSION, lifespan=lifespan)
configure_tracing(app, service_name="orchestrator")
# A shot plan is the one large request. The longest film the studio takes (10 hours in 8-second
# shots) is about 3.4 MB; a plan with the most shots allowed (5,000), richly described, 5.3 MB.
# Added early, so it runs late: a refusal shows in the metrics like any answer.
app.add_middleware(idempotency.IdempotencyMiddleware, settings=lambda: SETTINGS)
app.add_middleware(
    BodyLimitMiddleware,
    larger=(
        (
            r"/internal/productions/[^/]+/shot-plan",
            config.integer("STUDIO_MAX_SHOT_PLAN_BYTES"),
        ),
    ),
)
app.add_middleware(CutOffMiddleware)
_initialize_app_state(app)
api_error_answers.install(app)


# Map standard-error severities to HTTP status codes (Local-First Error Handling Standard).
_SEVERITY_STATUS = {
    ErrorSeverity.INFO: 200,
    ErrorSeverity.WARNING: 400,
    ErrorSeverity.RECOVERABLE: 400,
    ErrorSeverity.CRITICAL: 500,
    ErrorSeverity.FATAL: 500,
}


@app.exception_handler(FactoryError)
async def _factory_error_handler(request: Request, exc: FactoryError) -> Response:
    """Render a FactoryError as the secret-free user payload; log the full object.

    The user payload ({user_message, recovery_action, error_code}) is what Mission
    Control's parseError() upgrades into the four-line standard display. The full
    standard object (with developer_message) goes to structured logs only.
    """
    if exc.correlation_id is None:
        exc.correlation_id = api_errors.request_id_of(request.scope)
    LOGGER.warning("FactoryError %s: %s", exc.error_code, exc.to_dict())
    status = _SEVERITY_STATUS.get(exc.severity, 500)
    return api_error_answers.answer(
        request, status, exc.to_user_payload(), next_step=exc.recovery_action
    )


@app.exception_handler(SpendRefused)
async def _spend_refused_handler(request: Request, exc: SpendRefused) -> Response:
    """A writing or review call that would pass a spending cap: say which one."""
    return api_error_answers.answer(request, 409, str(exc), code=exc.api_code)


@app.exception_handler(DatabaseFailure)
async def _database_failure_handler(request: Request, exc: Exception) -> Response:
    """The database went away during a request: say so, and never repeat the request here."""
    if not is_passing_failure(exc):
        raise exc
    LOGGER.warning("%s ended by a database failure: %s", request.url.path, type(exc).__name__)
    reading = request.method in {"GET", "HEAD", "OPTIONS"}
    return api_error_answers.answer(
        request,
        503,
        DATABASE_AWAY if reading else DATABASE_AWAY_WHILE_SAVING,
        code="database_unavailable",
        headers={"Retry-After": DATABASE_RETRY_AFTER},
    )


@app.exception_handler(UnicodeEncodeError)
@app.exception_handler(UnstorableText)
async def _unstorable_text_handler(request: Request, exc: Exception) -> Response:
    """The caller's text has a character that can't be saved: their mistake, not a failure."""
    if not is_unstorable_text(exc):
        raise exc
    return api_error_answers.unstorable_text(request)


_PROBES = frozenset({"/health", "/livez", "/readyz", "/metrics"})


@app.middleware("http")
async def _request_metrics(request, call_next):
    started = time.perf_counter()
    method = request.method
    status_code = "500"
    correlation_id = api_errors.request_id_of(request.scope)
    response: Response | None = None
    try:
        response = await call_next(request)
        status_code = str(response.status_code)
        return response
    except Exception:
        # What the person was told to look for. Other loggers take a request id for a key.
        route = getattr(request.scope.get("route"), "path", "")
        audit_log("request_failed", request_id=correlation_id, method=method, route=route)
        raise
    finally:
        route = request.scope.get("route")
        path = route.path if route is not None else request.url.path
        if status_code >= "500" and path not in _PROBES:
            recent_errors.note(correlation_id)
        REQUEST_COUNTER.labels(method=method, path=path, status_code=status_code).inc()
        REQUEST_LATENCY.labels(method=method, path=path).observe(time.perf_counter() - started)
        if response is not None:
            response.headers["X-Correlation-Id"] = correlation_id
            trace_id = current_trace_id()
            if trace_id:
                response.headers["X-Trace-Id"] = trace_id


app.add_middleware(CutOffMiddleware)  # once more, around the one above
app.add_middleware(ReferenceMiddleware)  # around everything, so that every line has the number


@app.get("/health")
async def health() -> dict[str, Any]:
    _initialize_app_state(app)
    redis_ready, db_ready = await ensure_runtime_ready(app)
    redis_client = getattr(app.state, "redis", None)
    agent_heartbeat_task = getattr(app.state, "agent_heartbeat_task", None)

    redis_healthy = False
    if redis_ready and redis_client is not None:
        redis_healthy = await redis_answers(redis_client)

    object_storage_ready, jaeger_ready = await asyncio.gather(
        probe_object_storage(app.state.settings),
        probe_jaeger_ready(),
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
            live_ids = {str(h.get("agent_id", "")) for h in heartbeats if isinstance(h, dict)}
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
        "object_storage_ready": object_storage_ready,
        # Reachability and compliance capability are separate facts: the bucket can
        # be perfectly reachable and still be unable to hold a legal hold, in which
        # case every failed-audit artifact is refused. Reported alongside rather
        # than folded into object_storage_ready so neither masks the other.
        "object_storage_object_lock_ready": object_store.object_lock_ready(app.state.settings),
        "object_storage_endpoint": app.state.settings.object_storage_endpoint
        if app.state.settings.object_storage_enabled
        else None,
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
    object storage and tracing plus several DB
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
    object_storage_ready = await probe_object_storage(app.state.settings)
    # Last, so the answer is as fresh as the checks every two seconds allow.
    redis_ready, db_ready = await ensure_runtime_ready(app)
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
    if app.state.settings.object_storage_enabled:
        ready = ready and bool(object_storage_ready)
    if not ready:
        raise ApiProblem(
            503,
            code="not_ready",
            detail={
                "ready": False,
                "service": "orchestrator",
                "redis_ready": redis_ready,
                "db_ready": db_ready,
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


from .routes.audit import router as audit_router  # noqa: E402
from .routes.internal import router as internal_router  # noqa: E402
from .routes.operations import router as operations_router  # noqa: E402
from .routes.productions import router as productions_router  # noqa: E402


def _described() -> dict[str, Any]:
    """The API description, with the answers that the gateway passes on."""
    if app.openapi_schema is None:
        schema = FastAPI.openapi(app)
        api_answers.describe(schema, internal_operation)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = _described  # type: ignore[method-assign]  # FastAPI's documented override
app.include_router(audit_router)
app.include_router(internal_router)
app.include_router(operations_router)
app.include_router(productions_router)
