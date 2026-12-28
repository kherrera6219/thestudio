from __future__ import annotations

import hmac
import inspect
import json
import logging
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import ValidationError
from starlette.middleware.base import RequestResponseEndpoint

from shared_runtime import config, environments, known_secrets
from shared_runtime.agent_auth import verify_agent_message
from shared_runtime.body_limit import BodyLimitMiddleware
from shared_runtime.logging_config import configure_logging
from shared_runtime.reference import ReferenceMiddleware
from shared_runtime.version import VERSION

from . import delivery, messages
from .tracing import configure_tracing

configure_logging("protocol-bus-mcp")
config.check_at_start("protocol-bus-mcp")

try:
    import redis.asyncio as redis
except ModuleNotFoundError:
    redis = None  # type: ignore[assignment]  # optional import

REDIS_URL = config.text("REDIS_URL")
MCP_PORT = config.integer("MCP_PORT")
MAX_MESSAGE_BYTES = config.integer("MAX_MESSAGE_BYTES")
ENVIRONMENT = environments.current()
_MCP_API_KEY_RAW = config.text("MCP_API_KEY")
if not _MCP_API_KEY_RAW:
    if environments.is_strict(ENVIRONMENT):
        raise RuntimeError(
            f"MCP_API_KEY must be explicitly set in {ENVIRONMENT}. "
            "Generate a stable value with: openssl rand -hex 32. "
            "Auto-generation is not permitted there because the key "
            "changes on every container restart, silently breaking all clients."
        )
    # Development: auto-generate but log loudly so operators notice.
    _DEV_SESSION_NOTICE = (
        "MCP_API_KEY is not set. A random session key has been generated. "
        "This key will change on every restart. Set MCP_API_KEY explicitly "
        "in .env (see .env.example) to avoid breaking clients on restart."
    )
MCP_API_KEY = _MCP_API_KEY_RAW if _MCP_API_KEY_RAW else secrets.token_hex(32)
known_secrets.refuse_known(
    ENVIRONMENT, {"MCP_API_KEY": MCP_API_KEY, "REDIS_URL": known_secrets.url_password(REDIS_URL)}
)
MAX_RECIPIENTS = config.integer("MAX_RECIPIENTS")

# Per-agent HMAC message signing (opt-in, backward compatible). When enabled, the
# X-Agent-Signature header is verified against a per-agent secret resolved from
# AGENT_HMAC_SECRET_{SHORT_CODE} env vars (SHORT_CODE = agent id minus the AGENT-
# prefix, dashes → underscores; e.g. AGENT-31-PYTHON → AGENT_HMAC_SECRET_31_PYTHON).
AGENT_HMAC_SIGNING_ENABLED = config.flag("AGENT_HMAC_SIGNING_ENABLED")
AGENT_HMAC_MAX_AGE_SECONDS = config.integer("AGENT_HMAC_MAX_AGE_SECONDS")


def _agent_hmac_secret(agent_id: str) -> str | None:
    """Resolve the per-agent HMAC secret env var for *agent_id*.

    AGENT-31-PYTHON → AGENT_HMAC_SECRET_31_PYTHON. Returns None if unset/blank.
    """
    short_code = agent_id.strip().upper()
    if short_code.startswith("AGENT-"):
        short_code = short_code[len("AGENT-") :]
    env_name = f"AGENT_HMAC_SECRET_{short_code.replace('-', '_')}"
    secret = config.role_secret(env_name)
    return secret or None


LOGGER = logging.getLogger(__name__)
AGENT_ID_PATTERN = re.compile(r"^(?:STUDIO|AGENT)-\d{2}-[A-Z0-9_-]+$")

ALLOWED_PROTOCOLS = ("alpha", "beta", "delta", "sigma", "omega", "rho")
PRIORITY_LEVELS = ("low", "normal", "high", "critical")

REQUEST_COUNTER = Counter(
    "protocol_bus_mcp_http_requests_total",
    "Total HTTP requests served by protocol-bus MCP",
    ("method", "path", "status_code"),
)
REQUEST_LATENCY = Histogram(
    "protocol_bus_mcp_http_request_duration_seconds",
    "HTTP request latency in seconds for protocol-bus MCP",
    ("method", "path"),
)
MESSAGES_QUEUED = Counter(
    "protocol_bus_mcp_messages_queued_total",
    "Total protocol messages queued by MCP",
    ("protocol",),
)


# Message TTL — streams older than this age (seconds) are pruned (via XTRIM approximate)
MESSAGE_TTL_SECONDS = config.integer("MCP_MESSAGE_TTL_SECONDS")


def _require_mcp_api_key(x_api_key: str | None) -> None:
    """Validate X-API-Key against MCP_API_KEY, returning 401 when absent and 403 when wrong."""
    if not MCP_API_KEY:
        return
    provided = (x_api_key or "").strip()
    if not provided:
        LOGGER.warning("protocol-bus-mcp rejected request due to missing api key")
        raise HTTPException(status_code=401, detail="missing mcp api key")
    if not hmac.compare_digest(provided.encode("utf-8"), MCP_API_KEY.encode("utf-8")):
        LOGGER.warning("protocol-bus-mcp rejected request due to invalid api key")
        raise HTTPException(status_code=403, detail="invalid mcp api key")


def _is_valid_agent_id(value: str) -> bool:
    return bool(AGENT_ID_PATTERN.fullmatch(value.strip()))


def _normalized_recipients(value: str | list[str]) -> list[str]:
    if isinstance(value, str):
        recipient = value.strip()
        if not recipient:
            raise HTTPException(status_code=422, detail="recipient must not be empty")
        if recipient.lower() != "broadcast" and not _is_valid_agent_id(recipient):
            raise HTTPException(status_code=422, detail=f"invalid recipient id: {recipient}")
        return [recipient]

    recipients = [item.strip() for item in value if isinstance(item, str) and item.strip()]
    if not recipients:
        raise HTTPException(status_code=422, detail="recipient list must not be empty")
    if len(recipients) > MAX_RECIPIENTS:
        raise HTTPException(
            status_code=422,
            detail=f"recipient list exceeds maximum allowed recipients ({MAX_RECIPIENTS})",
        )
    invalid = [
        recipient
        for recipient in recipients
        if recipient.lower() != "broadcast" and not _is_valid_agent_id(recipient)
    ]
    if invalid:
        raise HTTPException(status_code=422, detail=f"invalid recipient id: {invalid[0]}")
    return sorted(set(recipients))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if not _MCP_API_KEY_RAW:
        LOGGER.error(_DEV_SESSION_NOTICE)
    LOGGER.info(
        "protocol-bus-mcp starting (environment=%s, mcp_api_key_set=%s)",
        ENVIRONMENT,
        bool(_MCP_API_KEY_RAW),
    )
    app.state.redis = None
    app.state.redis_ready = False
    if redis is not None:
        try:
            app.state.redis = redis.from_url(REDIS_URL, decode_responses=True)
            app.state.redis_ready = bool(await app.state.redis.ping())
        except Exception as exc:
            LOGGER.warning("protocol-bus-mcp failed to initialize redis client: %s", exc)
            app.state.redis = None
            app.state.redis_ready = False
    yield
    redis_client = getattr(app.state, "redis", None)
    if redis_client is not None:
        aclose = getattr(redis_client, "aclose", None)
        if callable(aclose):
            await aclose()
        else:
            close = getattr(redis_client, "close", None)
            if callable(close):
                result = close()
                if inspect.isawaitable(result):
                    await result


app = FastAPI(title="theStudio Protocol Bus MCP", version=VERSION, lifespan=lifespan)
configure_tracing(app, service_name="protocol-bus-mcp")
# Cut off at the limit while it arrives; _parse_message checks what is left.
app.add_middleware(BodyLimitMiddleware, max_bytes=MAX_MESSAGE_BYTES)


@app.middleware("http")
async def _request_metrics(request: Request, call_next: RequestResponseEndpoint) -> Response:
    started = time.perf_counter()
    method = request.method
    status_code = "500"
    try:
        response = await call_next(request)
        status_code = str(response.status_code)
        return response
    finally:
        route = request.scope.get("route")
        path = route.path if route is not None else request.url.path
        REQUEST_COUNTER.labels(method=method, path=path, status_code=status_code).inc()
        REQUEST_LATENCY.labels(method=method, path=path).observe(time.perf_counter() - started)


app.add_middleware(ReferenceMiddleware)


@app.get("/health")
async def health() -> dict[str, Any]:
    redis_client = getattr(app.state, "redis", None)
    redis_ready = False
    if redis_client is not None:
        try:
            redis_ready = bool(await redis_client.ping())
            app.state.redis_ready = redis_ready
        except Exception as exc:
            LOGGER.warning("protocol-bus-mcp redis ping failed during health check: %s", exc)
            redis_ready = False
            app.state.redis_ready = False
    return {
        "ok": redis_ready,
        "service": "protocol-bus-mcp",
        "redis_ready": redis_ready,
        "allowed_protocols": list(ALLOWED_PROTOCOLS),
        "max_message_bytes": MAX_MESSAGE_BYTES,
    }


@app.get("/readyz")
async def readyz() -> dict[str, Any]:
    redis_client = getattr(app.state, "redis", None)
    if redis_client is None:
        app.state.redis_ready = False
        raise HTTPException(status_code=503, detail="redis unavailable")
    try:
        redis_ready = bool(await redis_client.ping())
        app.state.redis_ready = redis_ready
    except Exception as exc:
        app.state.redis_ready = False
        LOGGER.warning("protocol-bus-mcp redis ping failed during readiness check")
        raise HTTPException(status_code=503, detail="redis unavailable") from exc
    if not redis_ready:
        raise HTTPException(status_code=503, detail="redis unavailable")
    return {"ready": True, "service": "protocol-bus-mcp", "redis_ready": redis_ready}


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


def _counter_value_by_protocol(counter: Counter) -> dict[str, float]:
    """Read a labeled Counter's current per-protocol values via the public
    ``collect()`` API (no private ``_value`` attribute access)."""
    values: dict[str, float] = {}
    for metric_family in counter.collect():
        for sample in metric_family.samples:
            if not sample.name.endswith("_total"):
                continue
            protocol = sample.labels.get("protocol")
            if protocol:
                values[protocol] = sample.value
    return values


@app.get("/lane-stats")
async def lane_stats(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    """Read-only per-lane activity snapshot for PBLA-05 observability.

    No new producers — reads the same Prometheus counters and DLQ streams
    every ``/send``/``/dlq`` call already maintains.
    """
    _require_mcp_api_key(x_api_key)
    redis_client = getattr(app.state, "redis", None)
    redis_ready = bool(getattr(app.state, "redis_ready", False))
    queued = _counter_value_by_protocol(MESSAGES_QUEUED)
    dlq_writes = _counter_value_by_protocol(delivery.DLQ_WRITES)
    deduplicated = _counter_value_by_protocol(delivery.MESSAGES_DEDUPLICATED)
    replayed = _counter_value_by_protocol(delivery.MESSAGES_REPLAYED)

    lanes: dict[str, Any] = {}
    for protocol in ALLOWED_PROTOCOLS:
        dlq_depth: int | None = None
        if redis_client is not None and redis_ready:
            try:
                dlq_depth = await redis_client.xlen(f"dlq:{protocol}")
            except Exception as exc:
                LOGGER.warning(
                    "protocol-bus-mcp lane-stats: dlq xlen failed for %s: %s",
                    protocol,
                    exc,
                )
        lanes[protocol] = {
            "messages_queued_total": queued.get(protocol, 0.0),
            "dlq_writes_total": dlq_writes.get(protocol, 0.0),
            "messages_deduplicated_total": deduplicated.get(protocol, 0.0),
            "messages_replayed_total": replayed.get(protocol, 0.0),
            "dlq_depth": dlq_depth,
        }

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "redis_ready": redis_ready,
        "lanes": lanes,
    }


@app.get("/dlq")
async def list_dlq(
    protocol: str,
    limit: int = 50,
    offset: int = 0,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_mcp_api_key(x_api_key)
    if protocol not in ALLOWED_PROTOCOLS:
        raise HTTPException(status_code=422, detail=f"unsupported protocol: {protocol}")

    redis_client = getattr(app.state, "redis", None)
    if redis_client is None or not bool(getattr(app.state, "redis_ready", False)):
        raise HTTPException(status_code=503, detail="redis unavailable")

    stream = f"dlq:{protocol}"
    limit = min(max(limit, 1), 200)
    offset = min(max(offset, 0), delivery.MAX_STREAM_LEN)
    entries = await redis_client.xrevrange(stream, count=offset + limit)
    sliced = entries[offset:]
    return {
        "protocol": protocol,
        "stream": stream,
        "count": len(sliced),
        "offset": offset,
        "items": [
            {
                "entry_id": entry_id,
                "error": values.get("error", ""),
                "payload": values.get("payload", ""),
                "ts": values.get("ts", ""),
            }
            for entry_id, values in sliced
        ],
    }


def _parse_message(raw_body: bytes) -> messages.SendMessageRequest:
    if len(raw_body) > MAX_MESSAGE_BYTES:
        raise HTTPException(status_code=413, detail="payload exceeds 1MB limit")
    try:
        body = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"invalid JSON payload: {exc}") from exc
    try:
        message = messages.SendMessageRequest.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    if not _is_valid_agent_id(message.sender):
        raise HTTPException(status_code=422, detail=f"invalid sender id: {message.sender}")
    return message


def _require_sender(
    message: messages.SendMessageRequest,
    agent_id: str | None,
    api_key: str | None,
    signature: str | None,
) -> None:
    """The caller must hold the bus key and be the sender it names.

    With ``AGENT_HMAC_SIGNING_ENABLED`` it must also sign the payload with its own secret;
    otherwise ``X-Agent-Signature`` is ignored.
    """
    _require_mcp_api_key(api_key)
    claimed = (agent_id or "").strip()
    if claimed != message.sender:
        LOGGER.warning(
            "protocol-bus-mcp rejected sender mismatch header=%s sender=%s",
            claimed,
            message.sender,
        )
        raise HTTPException(status_code=403, detail="sender identity mismatch")
    if not AGENT_HMAC_SIGNING_ENABLED:
        return
    if not signature:
        LOGGER.warning(
            "protocol-bus-mcp rejected sender=%s: missing X-Agent-Signature "
            "while AGENT_HMAC_SIGNING_ENABLED",
            message.sender,
        )
        raise HTTPException(status_code=401, detail="missing agent signature")
    secret = _agent_hmac_secret(message.sender)
    if not secret:
        LOGGER.warning(
            "protocol-bus-mcp rejected sender=%s: no HMAC secret configured",
            message.sender,
        )
        raise HTTPException(status_code=401, detail="agent signing secret not configured")
    if not verify_agent_message(
        message.sender,
        secret,
        message.payload,
        signature,
        max_age_seconds=AGENT_HMAC_MAX_AGE_SECONDS,
    ):
        LOGGER.warning(
            "protocol-bus-mcp rejected sender=%s: invalid agent signature",
            message.sender,
        )
        raise HTTPException(status_code=401, detail="invalid agent signature")


@app.post("/send")
async def send_message(
    request: Request,
    x_agent_id: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
    x_agent_signature: str | None = Header(default=None),
) -> JSONResponse:
    message = _parse_message(await request.body())
    _require_sender(message, x_agent_id, x_api_key, x_agent_signature)

    recipients = _normalized_recipients(message.recipient)
    channels = delivery.resolve_channels(message.protocol, recipients)
    try:
        protocol_payload = messages.validate_protocol_payload(message.protocol, message.payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors()) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    envelope = messages.MessageEnvelope(
        message_id=f"msg-{uuid.uuid4()}",
        schema_version=message.schema_version,
        protocol=message.protocol,
        sender=message.sender,
        recipient=recipients if len(recipients) > 1 else recipients[0],
        correlation_id=message.correlation_id or f"corr-{uuid.uuid4()}",
        priority=message.priority,
        timestamp=datetime.now(UTC).isoformat(),
        payload=protocol_payload,
        traceparent=message.traceparent or request.headers.get("traceparent"),
        tracestate=message.tracestate or request.headers.get("tracestate"),
    )

    redis_client = getattr(app.state, "redis", None)
    if redis_client is None or not bool(getattr(app.state, "redis_ready", False)):
        raise HTTPException(status_code=503, detail="redis unavailable")
    # The room check comes before the two that record the message, so that the retry it
    # asks for is accepted.
    await delivery.require_room(redis_client, channels)
    await delivery.require_new(redis_client, envelope)
    receipt: dict[str, Any] = {
        "message_id": envelope.message_id,
        "schema_version": message.schema_version,
        "protocol": message.protocol,
        "channels": channels,
        "queued_at": envelope.timestamp,
    }
    if await delivery.already_queued(redis_client, envelope):
        # 200, not 409: sending the same message twice is not the caller's error.
        return JSONResponse(content={**receipt, "deduplicated": True})

    try:
        await delivery.publish(redis_client, channels, envelope)
        MESSAGES_QUEUED.labels(protocol=message.protocol).inc()
    except Exception as exc:
        await delivery.write_dlq(
            redis_client, message.protocol, json.loads(await request.body()), str(exc)
        )
        LOGGER.exception("protocol-bus-mcp failed to publish protocol message")
        await delivery.forget_message(redis_client, envelope.correlation_id)
        raise HTTPException(status_code=503, detail="failed to publish message") from exc
    return JSONResponse(content=receipt)
