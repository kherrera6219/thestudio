from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import Response
from starlette.middleware.base import RequestResponseEndpoint

from shared_runtime import (
    api_answers,
    api_error_answers,
    api_errors,
    config,
    http_pool,
    recent_errors,
)
from shared_runtime.api_models import internal_operation
from shared_runtime.body_limit import BodyLimitMiddleware
from shared_runtime.cut_off import CutOffMiddleware
from shared_runtime.errors import ErrorSeverity, FactoryError
from shared_runtime.logging_config import audit_log
from shared_runtime.reference import ReferenceMiddleware
from shared_runtime.version import VERSION

from . import idempotency, job_keeper, readiness, storage, studio_maintenance, work_pools
from .boot import SETTINGS
from .heartbeat_service import agent_heartbeat_loop
from .orchestrator_metrics import REQUEST_COUNTER, REQUEST_LATENCY
from .readiness import DATABASE_AWAY, DATABASE_RETRY_AFTER
from .routes.audit import router as audit_router
from .routes.internal import router as internal_router
from .routes.operations import router as operations_router
from .routes.probes import router as probes_router
from .routes.productions import router as productions_router
from .runtime import runtime_self_heal_loop
from .storage_core import (
    DatabaseFailure,
    UnstorableText,
    is_passing_failure,
    is_unstorable_text,
)
from .storage_spend import SpendRefused
from .tracing import configure_tracing, current_trace_id

LOGGER = logging.getLogger(__name__)

DATABASE_AWAY_WHILE_SAVING = (
    "The studio's database stopped answering, so this may not have been saved. "
    "Check what is there, then try again shortly."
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
            redis_ready, _ = await readiness.ensure_runtime_ready(app)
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
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    work_pools.install(asyncio.get_running_loop())
    readiness.initialize_app_state(app)

    try:
        storage.init_connection_pool(app.state.settings)
    except Exception:
        # Fail open: if the pool cannot be created at boot (dependency missing
        # or DB unreachable), readiness stays false via ensure_runtime_ready and
        # the self-heal loop retries. Storage calls surface the error lazily.
        LOGGER.warning("connection pool initialization failed at startup", exc_info=True)

    try:
        await readiness.ensure_runtime_ready(app)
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

    await http_pool.close()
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
        # One picture of 4 MB in base64, and the fields around it.
        (r"/internal/productions/[^/]+/own-picture", 6_000_000),
    ),
)
app.add_middleware(CutOffMiddleware)
app.state.settings = SETTINGS
readiness.initialize_app_state(app)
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
async def _request_metrics(request: Request, call_next: RequestResponseEndpoint) -> Response:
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


def _described() -> dict[str, Any]:
    """The API description, with the answers that the gateway passes on."""
    if app.openapi_schema is None:
        schema = FastAPI.openapi(app)
        api_answers.describe(schema, internal_operation)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = _described  # type: ignore[method-assign]  # FastAPI's documented override
app.include_router(probes_router)
app.include_router(audit_router)
app.include_router(internal_router)
app.include_router(operations_router)
app.include_router(productions_router)
