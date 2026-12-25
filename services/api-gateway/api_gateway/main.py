import hashlib
import hmac
import logging
import os
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from prometheus_client import REGISTRY, Counter, Histogram
from pydantic import BaseModel, Field

from api_gateway.routers.operations import build_operations_router
from api_gateway.routers.productions import build_productions_router
from api_gateway.routers.system import build_system_router
from shared_runtime.logging_config import configure_logging

from .middleware import (
    INTERNAL_MTLS_CA_CERT,
    INTERNAL_MTLS_CLIENT_CERT,
    INTERNAL_MTLS_CLIENT_KEY,
    INTERNAL_MTLS_ENABLED,
    OIDC_REQUIRED_TENANT,
    OIDC_STRICT_CLAIMS,
    build_mtls_ssl_context,
    validate_strict_oidc_claims,
)
from .schemas import (  # noqa: F401
    _METADATA_MAX_BYTES,
    AlertStateUpdate,
    BuilderPreviewRequest,
    MissionAttachment,
    MissionCreate,
    MissionRecord,
    MissionStateUpdate,
)
from .security_scans import (
    build_prompt_input_scan as _build_prompt_input_scan,  # noqa: F401
)
from .security_scans import (
    build_sensitive_input_scan as _build_sensitive_input_scan,  # noqa: F401
)
from .security_scans import (
    metadata_prompt_fields as _metadata_prompt_fields,  # noqa: F401
)
from .stream_helpers import (
    decode_state_stream_event as _decode_state_stream_event,  # noqa: F401
)
from .stream_helpers import (
    is_stream_event_allowed as _is_stream_event_allowed,  # noqa: F401
)
from .stream_helpers import (
    parse_stream_json as _parse_stream_json,  # noqa: F401
)
from .stream_helpers import (
    sse_event_block as _sse_event_block,  # noqa: F401
)
from .stream_helpers import (
    state_stream_sse_generator as _state_stream_sse_generator_impl,
)
from .tracing import configure_tracing, current_trace_id

try:
    import redis.asyncio as redis
    from redis.exceptions import ConnectionError as _RedisConnectionError
except ModuleNotFoundError:
    # Optional imports: the gateway runs without redis/jwt in minimal setups.
    redis = None  # type: ignore[assignment]
    _RedisConnectionError = type(None)  # type: ignore[assignment,misc]  # never matched

try:
    import jwt
    from jwt import PyJWKClient
except ModuleNotFoundError:
    jwt = None  # type: ignore[assignment]
    PyJWKClient = None  # type: ignore[assignment,misc]

ORCHESTRATOR_URL = os.getenv("ORCHESTRATOR_URL", "http://orchestrator:8001")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
INTAKE_STREAM = os.getenv("INTAKE_STREAM", "missions.intake")
STATE_STREAM = os.getenv("STATE_STREAM", "missions.state")
INTAKE_TOPIC = os.getenv("INTAKE_TOPIC", "intake.feature_contract.created")
MAX_STREAM_LEN = int(os.getenv("MAX_STREAM_LEN", "20000"))
CORS_ALLOW_ORIGINS = os.getenv("CORS_ALLOW_ORIGINS", "http://localhost:3200")
INTERNAL_SERVICE_API_KEY = os.getenv("INTERNAL_SERVICE_API_KEY", "")
# Gateway-side API key registry used to authorize callers in api_key mode.
# Mirrors the orchestrator's role model so the gateway never elevates anonymous
# callers with its own privileged INTERNAL_SERVICE_API_KEY.
#   ORCHESTRATOR_ADMIN_API_KEY    -> {admin, mutate, internal, read}
#   ORCHESTRATOR_READONLY_API_KEY -> {read}
#   ORCHESTRATOR_API_KEYS         -> "key=role1,role2;otherkey=role3"
ORCHESTRATOR_ADMIN_API_KEY = os.getenv("ORCHESTRATOR_ADMIN_API_KEY", "").strip()
ORCHESTRATOR_READONLY_API_KEY = os.getenv("ORCHESTRATOR_READONLY_API_KEY", "").strip()
ORCHESTRATOR_API_KEYS = os.getenv("ORCHESTRATOR_API_KEYS", "")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
# Defaults to "block" (not "log"): OWASP LLM01 prompt-injection attempts
# should be rejected out of the box, not merely recorded while the mission
# proceeds. Operators can opt back into observability-only mode by setting
# PROMPT_GUARD_MODE=log explicitly.
PROMPT_GUARD_MODE = os.getenv("PROMPT_GUARD_MODE", "block").strip().lower()
PROMPT_GUARD_BLOCK_LEVEL = os.getenv("PROMPT_GUARD_BLOCK_LEVEL", "high").strip().lower()
AUTH_MODE = os.getenv("AUTH_MODE", "api_key").strip().lower()
ALLOWED_AUTH_MODES = {"api_key", "hybrid", "oidc"}
OIDC_ISSUER_URL = os.getenv("OIDC_ISSUER_URL", "").strip()
OIDC_AUDIENCE = os.getenv("OIDC_AUDIENCE", "").strip()
OIDC_JWKS_URL = os.getenv("OIDC_JWKS_URL", "").strip()
OIDC_SHARED_SECRET = os.getenv("OIDC_SHARED_SECRET", "").strip()
OIDC_REQUIRED_ROLE = os.getenv("OIDC_REQUIRED_ROLE", "mutate").strip().lower() or "mutate"
OIDC_OPERATOR_ROLE = os.getenv("OIDC_OPERATOR_ROLE", "observe").strip().lower() or "observe"
OIDC_ENFORCE_OPERATOR_ROUTES = os.getenv(
    "OIDC_ENFORCE_OPERATOR_ROUTES", "true"
).strip().lower() in {"1", "true", "yes", "on"}
# DANGER: when true, ALL operator-route authorization is disabled. Defaults to "false";
# set true only for local dev debugging. A startup warning is logged if enabled in production.
GATEWAY_ADMIN_BYPASS: bool = os.getenv("GATEWAY_ADMIN_BYPASS", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
OIDC_ROLE_CLAIMS = tuple(
    claim.strip()
    for claim in os.getenv("OIDC_ROLE_CLAIMS", "roles,role,permissions").split(",")
    if claim.strip()
)
OIDC_SCOPE_CLAIMS = tuple(
    claim.strip()
    for claim in os.getenv("OIDC_SCOPE_CLAIMS", "scope,scp").split(",")
    if claim.strip()
)
OIDC_ALLOWED_ALGORITHMS = [
    algorithm.strip()
    for algorithm in os.getenv("OIDC_ALLOWED_ALGORITHMS", "RS256").split(",")
    if algorithm.strip()
] or ["RS256"]
OIDC_LEEWAY_SECONDS = max(0.0, float(os.getenv("OIDC_LEEWAY_SECONDS", "60")))
IDEMPOTENCY_TTL_SECONDS = int(os.getenv("IDEMPOTENCY_TTL_SECONDS", "86400"))
IDEMPOTENCY_PROCESSING_TTL_SECONDS = max(
    30,
    int(os.getenv("IDEMPOTENCY_PROCESSING_TTL_SECONDS", "120")),
)
IDEMPOTENCY_KEY_PREFIX = "idempotency:missions"
_SAFE_PATH_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


MISSION_CREATE_UPSTREAM_MAX_ATTEMPTS = max(
    1,
    int(os.getenv("MISSION_CREATE_UPSTREAM_MAX_ATTEMPTS", "4")),
)
MISSION_CREATE_UPSTREAM_RETRY_DELAY_SECONDS = max(
    0.0,
    float(os.getenv("MISSION_CREATE_UPSTREAM_RETRY_DELAY_SECONDS", "0.5")),
)
API_RATE_LIMIT_PER_MINUTE = int(os.getenv("API_RATE_LIMIT_PER_MINUTE", "120"))
# Safe (read-only) methods get their own, larger budget. Polling a dashboard is
# not abuse, and counting it against the same allowance as mission creation let
# a single open browser tab 429 every other client. Writes keep the tighter
# limit above -- this separates the buckets, it does not relax the write one.
API_READ_RATE_LIMIT_PER_MINUTE = int(
    os.getenv("API_READ_RATE_LIMIT_PER_MINUTE", str(max(600, API_RATE_LIMIT_PER_MINUTE * 5)))
)
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
RATE_LIMIT_KEY_PREFIX = "ratelimit:api-gateway"
_RATE_LIMIT_HMAC_RAW = os.getenv("RATE_LIMIT_HMAC_KEY", "").strip()
if not _RATE_LIMIT_HMAC_RAW:
    if ENVIRONMENT == "production":
        raise RuntimeError(
            "RATE_LIMIT_HMAC_KEY must be set explicitly in production. "
            "The previous default 'ratelimit-default' is a well-known pepper."
        )
    _RATE_LIMIT_HMAC_RAW = "ratelimit-default"
    logging.getLogger(__name__).warning(
        "RATE_LIMIT_HMAC_KEY is unset; using the well-known development default. "
        "Set an explicit key before any non-local deployment."
    )
elif ENVIRONMENT == "production" and _RATE_LIMIT_HMAC_RAW == "ratelimit-default":
    raise RuntimeError(
        "RATE_LIMIT_HMAC_KEY must not be the well-known 'ratelimit-default' in production."
    )
RATE_LIMIT_HMAC_KEY = _RATE_LIMIT_HMAC_RAW.encode()
# X-Forwarded-For is caller-supplied and unauthenticated. Only honor it for
# rate-limit bucketing when explicitly enabled by an operator who has a
# trusted reverse proxy stripping/overwriting the header before it reaches
# this service -- otherwise any anonymous caller can set a fresh random value
# per request and trivially bypass IP-based rate limiting.
GATEWAY_TRUST_PROXY_HEADERS = os.getenv("GATEWAY_TRUST_PROXY_HEADERS", "false").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
LIVE_STREAM_BLOCK_MS = int(os.getenv("LIVE_STREAM_BLOCK_MS", "5000"))
LIVE_STREAM_KEEPALIVE_SECONDS = float(os.getenv("LIVE_STREAM_KEEPALIVE_SECONDS", "15"))
LIVE_STREAM_COUNT = int(os.getenv("LIVE_STREAM_COUNT", "50"))
CORS_ALLOW_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
CORS_ALLOW_HEADERS = [
    "Accept",
    "Authorization",
    "Content-Type",
    "Idempotency-Key",
    "X-API-Key",
]
CORS_EXPOSE_HEADERS = [
    "Retry-After",
    "X-RateLimit-Limit",
    "X-RateLimit-Remaining",
    "X-Trace-Id",
]
PAYLOAD_REF_PATTERN = re.compile(r"^registry://")
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6.1-terrea")
OPENAI_TIMEOUT_SECONDS = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "20"))
OPENAI_REASONING_EFFORT = os.getenv("OPENAI_REASONING_EFFORT", "high").strip().lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com/v1").rstrip("/")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5").strip()
ANTHROPIC_TIMEOUT_SECONDS = float(os.getenv("ANTHROPIC_TIMEOUT_SECONDS", "20"))
ANTHROPIC_VERSION = os.getenv("ANTHROPIC_VERSION", "2023-06-01").strip()
ANTHROPIC_THINKING_MODE = os.getenv("ANTHROPIC_THINKING_MODE", "enabled").strip().lower()
ANTHROPIC_THINKING_BUDGET_TOKENS = int(os.getenv("ANTHROPIC_THINKING_BUDGET_TOKENS", "8192"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_BASE_URL = os.getenv(
    "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
).rstrip("/")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-tiered").strip()
GEMINI_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "20"))
GEMINI_THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "-1"))
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "high").strip().lower()
# Selectable models. Superseded Gemini Flash revisions (3.5, 3.6) were removed
# once 3.7 became the standard: they were no longer offered in Mission Control's
# model picker but were still accepted here, so a stale stored pin kept routing
# live missions to an older model. Historical missions are unaffected — this
# gates new selections, not records already written.
ALLOWED_LLM_MODELS: dict[str, str] = {
    "gpt-6.1-terrea": "openai",
    "gpt-5.6": "openai",
    "claude-opus-5-5": "anthropic",
    "claude-ops-5.5": "anthropic",
    "claude-opus-5.5": "anthropic",
    "claude-opus-4-8": "anthropic",
    "gemini-4-tiered": "gemini",
    "gemini-4-carbon": "gemini",
    "gemini-4-neon": "gemini",
    "gemini-helium": "gemini",
    "gemini-4-hydrogen": "gemini",
    "gemini-4-argon": "gemini",
    "gemini-3.8-flash": "gemini",
    "gemini-3.7-flash": "gemini",
}


def _registered_prometheus_collector(name: str) -> Any | None:
    collectors = getattr(REGISTRY, "_names_to_collectors", {})
    candidate_names = [name]
    if name.endswith("_total"):
        candidate_names.append(name.removesuffix("_total"))
    else:
        candidate_names.append(f"{name}_total")
    for candidate_name in candidate_names:
        collector = collectors.get(candidate_name)
        if collector is not None:
            return collector
    return None


def _counter(name: str, documentation: str, labelnames: tuple[str, ...] = ()) -> Any:
    collector = _registered_prometheus_collector(name)
    if collector is not None:
        return collector
    try:
        return Counter(name, documentation, labelnames)
    except ValueError:
        collector = _registered_prometheus_collector(name)
        if collector is not None:
            return collector
        raise


def _histogram(name: str, documentation: str, labelnames: tuple[str, ...] = ()) -> Any:
    collector = _registered_prometheus_collector(name)
    if collector is not None:
        return collector
    try:
        return Histogram(name, documentation, labelnames)
    except ValueError:
        collector = _registered_prometheus_collector(name)
        if collector is not None:
            return collector
        raise


REQUEST_COUNTER = _counter(
    "api_gateway_http_requests_total",
    "Total HTTP requests served by api-gateway",
    ("method", "path", "status_code"),
)
REQUEST_LATENCY = _histogram(
    "api_gateway_http_request_duration_seconds",
    "HTTP request latency in seconds for api-gateway",
    ("method", "path"),
)
LIVE_STREAM_CONNECTIONS = _counter(
    "api_gateway_live_stream_connections_total",
    "Total SSE live-stream connections accepted by api-gateway",
)
LIVE_STREAM_EVENTS = _counter(
    "api_gateway_live_stream_events_total",
    "Total events emitted by api-gateway live stream",
    ("event_type",),
)
LIVE_STREAM_ERRORS = _counter(
    "api_gateway_live_stream_errors_total",
    "Total errors observed in api-gateway live stream",
    ("reason",),
)
AUTH_FAILURES_TOTAL = _counter(
    "factory_auth_failures_total",
    "Authentication failures",
    # reason = invalid_key | expired_token | insufficient_role | missing_auth
    ("reason", "route_prefix"),
)
configure_logging("api-gateway")
LOGGER = logging.getLogger(__name__)
VALID_AUTH_MODES = {"api_key", "hybrid", "oidc"}
if AUTH_MODE not in VALID_AUTH_MODES:
    raise RuntimeError(
        f"Invalid AUTH_MODE '{AUTH_MODE}'. "
        f"Valid values: {', '.join(sorted(VALID_AUTH_MODES))}. "
        "Set AUTH_MODE to a valid value before starting the service."
    )
LOGGER.info("api-gateway auth mode active: %s (environment=%s)", AUTH_MODE, ENVIRONMENT)
_OIDC_JWKS_CLIENT: Any | None = None

if Path("/app/schemas").exists() and Path("/app/protocol").exists():
    REPO_ROOT = Path("/app")
else:
    REPO_ROOT = Path(__file__).resolve().parents[3]
EVENT_SCHEMA_PATH = Path(
    os.getenv("EVENT_SCHEMA_PATH", str(REPO_ROOT / "schemas/event.envelope.schema.json"))
)
TOPICS_PATH = Path(os.getenv("TOPICS_PATH", str(REPO_ROOT / "protocol/topics.yaml")))


async def _dependency_status() -> dict[str, bool]:
    redis_client = getattr(app.state, "redis", None)
    orchestrator_healthy = False
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            # Probe orchestrator liveness (/livez), not /health: /health issues
            # live readiness probes to optional backends and can be slow under
            # cold-start contention, which would make this gateway's own health
            # inherit that latency. /livez returns 200 as soon as the process can
            # serve. Deep readiness remains available via the orchestrator /readyz.
            response = await client.get(f"{ORCHESTRATOR_URL}/livez")
            orchestrator_healthy = response.status_code == 200
    except httpx.RequestError as exc:
        LOGGER.warning("orchestrator liveness check failed: %s", exc)
        orchestrator_healthy = False

    redis_healthy = False
    if redis_client is not None:
        try:
            redis_healthy = bool(await redis_client.ping())
            app.state.redis_ready = redis_healthy
        except Exception as exc:
            LOGGER.warning("redis ping failed: %s", exc)
            redis_healthy = False
            app.state.redis_ready = False

    return {"orchestrator_healthy": orchestrator_healthy, "redis_healthy": redis_healthy}


def _client_identifier(request: Request) -> str:
    api_key = request.headers.get("x-api-key")
    if api_key:
        # HMAC-SHA256 is intentional here: this is a rate-limit bucket key, not password storage.
        # Fast, deterministic, keyed hashing is required — bcrypt/argon2 would break rate limiting
        # (non-deterministic salts) and add unacceptable per-request latency.
        digest = hmac.digest(RATE_LIMIT_HMAC_KEY, api_key.encode("utf-8"), "sha256").hex()
        return f"api-key:{digest}"

    forwarded_for = (
        request.headers.get("x-forwarded-for", "") if GATEWAY_TRUST_PROXY_HEADERS else ""
    )
    if forwarded_for:
        client_ip = forwarded_for.split(",")[0].strip()
    else:
        client_ip = request.client.host if request.client is not None else "unknown"
    return f"ip:{client_ip}"


async def _check_rate_limit(
    redis_client: Any,
    identifier: str,
    *,
    limit: int | None = None,
    bucket: str = "all",
) -> tuple[bool, int, int]:
    """Count one request against *bucket* for *identifier*.

    Read and write traffic use separate buckets so they cannot starve each
    other. Mission Control polls ~13 read requests per cycle on the same
    credential the rest of the system uses, which exhausted a single shared
    120/min budget and made mission creation return 429 -- an open browser tab
    denied service to every other client, including the live test suite.
    """
    # Resolved here, not as a default argument: a default binds at definition
    # time, so a reconfigured or monkeypatched module constant would be ignored.
    effective_limit = API_RATE_LIMIT_PER_MINUTE if limit is None else limit
    window = int(time.time() // RATE_LIMIT_WINDOW_SECONDS)
    identifier_hash = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
    key = f"{RATE_LIMIT_KEY_PREFIX}:{bucket}:{identifier_hash}:{window}"
    ttl = RATE_LIMIT_WINDOW_SECONDS + 5
    pipeline_fn = getattr(redis_client, "pipeline", None)
    if callable(pipeline_fn):
        async with pipeline_fn(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, ttl, nx=True)
            results = await pipe.execute()
        current = int(results[0])
    else:
        current = int(await redis_client.incr(key))
        if current == 1:
            await redis_client.expire(key, ttl)

    retry_after = RATE_LIMIT_WINDOW_SECONDS - int(time.time() % RATE_LIMIT_WINDOW_SECONDS)
    remaining = max(0, effective_limit - current)
    return current > effective_limit, retry_after, remaining


async def _state_stream_sse_generator(
    redis_client: Any,
    *,
    mission_id: str | None,
    include_agent_events: bool,
    last_event_id: str | None,
) -> AsyncIterator[str]:
    async for chunk in _state_stream_sse_generator_impl(
        redis_client,
        mission_id=mission_id,
        include_agent_events=include_agent_events,
        last_event_id=last_event_id,
        intake_stream=INTAKE_STREAM,
        state_stream=STATE_STREAM,
        live_stream_count=LIVE_STREAM_COUNT,
        live_stream_block_ms=LIVE_STREAM_BLOCK_MS,
        live_stream_keepalive_seconds=LIVE_STREAM_KEEPALIVE_SECONDS,
        live_stream_events=LIVE_STREAM_EVENTS,
        live_stream_errors=LIVE_STREAM_ERRORS,
    ):
        yield chunk


def _gateway_api_key_roles() -> dict[str, set[str]]:
    """Build the gateway's API-key→roles map from configured keys.

    Mirrors the orchestrator's role model so api_key-mode callers are
    authorized at the gateway instead of being silently elevated with the
    privileged internal service key.
    """
    mapping: dict[str, set[str]] = {}
    if ORCHESTRATOR_ADMIN_API_KEY:
        mapping[ORCHESTRATOR_ADMIN_API_KEY] = {"admin", "mutate", "internal", "read"}
    if INTERNAL_SERVICE_API_KEY.strip():
        mapping.setdefault(
            INTERNAL_SERVICE_API_KEY.strip(), {"worker", "mutate", "internal", "read"}
        )
    if ORCHESTRATOR_READONLY_API_KEY:
        mapping.setdefault(ORCHESTRATOR_READONLY_API_KEY, {"read"})
    for entry in (part.strip() for part in ORCHESTRATOR_API_KEYS.split(";") if part.strip()):
        if "=" not in entry:
            continue
        key, roles_csv = entry.split("=", 1)
        roles = {role.strip().lower() for role in roles_csv.split(",") if role.strip()}
        if key.strip() and roles:
            mapping[key.strip()] = roles
    return mapping


def _match_gateway_api_key(candidate: str) -> set[str] | None:
    # Constant-time compare against every configured key to avoid leaking which
    # keys exist via timing. Mirrors orchestrator.auth._match_api_key.
    candidate_bytes = candidate.encode("utf-8")
    matched: set[str] | None = None
    for stored_key, roles in _gateway_api_key_roles().items():
        if hmac.compare_digest(candidate_bytes, stored_key.encode("utf-8")):
            matched = roles
    return matched


def _require_api_key_role(x_api_key: str | None, required_role: str) -> None:
    """Validate ``X-API-Key`` against configured gateway keys for api_key mode.

    Raises 401 if the header is missing or unknown, 403 if the key lacks the
    required role.
    """
    if not x_api_key:
        raise HTTPException(status_code=401, detail="x-api-key header is required")
    roles = _match_gateway_api_key(x_api_key)
    if roles is None:
        raise HTTPException(status_code=401, detail="invalid api key")
    if required_role and required_role not in roles:
        raise HTTPException(status_code=403, detail="insufficient role for endpoint")


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.strip().lower() != "bearer":
        return None
    candidate = token.strip()
    return candidate or None


def _tokens_from_claim_value(value: Any) -> set[str]:
    if isinstance(value, str):
        raw_items = value.replace(",", " ").split()
        return {item.strip().lower() for item in raw_items if item.strip()}
    if isinstance(value, list):
        normalized: set[str] = set()
        for item in value:
            if isinstance(item, str) and item.strip():
                normalized.add(item.strip().lower())
        return normalized
    return set()


def _claim_includes_required_role(claims: dict[str, Any], required_role: str) -> bool:
    required = required_role.strip().lower()
    if not required:
        return True

    tokens: set[str] = set()
    for claim_name in OIDC_ROLE_CLAIMS + OIDC_SCOPE_CLAIMS:
        tokens.update(_tokens_from_claim_value(claims.get(claim_name)))

    return required in tokens


def _decode_oidc_token(token: str) -> dict[str, Any]:
    if jwt is None:
        raise HTTPException(status_code=503, detail="oidc auth dependencies are unavailable")

    decode_kwargs: dict[str, Any] = {
        "algorithms": OIDC_ALLOWED_ALGORITHMS or ["RS256"],
        "leeway": OIDC_LEEWAY_SECONDS,
        "options": {
            "verify_aud": bool(OIDC_AUDIENCE),
            "verify_iss": bool(OIDC_ISSUER_URL),
        },
    }
    if OIDC_AUDIENCE:
        decode_kwargs["audience"] = OIDC_AUDIENCE
    if OIDC_ISSUER_URL:
        decode_kwargs["issuer"] = OIDC_ISSUER_URL

    try:
        if OIDC_SHARED_SECRET:
            decoded = jwt.decode(token, OIDC_SHARED_SECRET, **decode_kwargs)
        else:
            if PyJWKClient is None:
                raise HTTPException(
                    status_code=503,
                    detail="oidc jwks validation is unavailable",
                )
            jwks_url = OIDC_JWKS_URL
            if not jwks_url and OIDC_ISSUER_URL:
                jwks_url = f"{OIDC_ISSUER_URL.rstrip('/')}/.well-known/jwks.json"
            if not jwks_url:
                raise HTTPException(
                    status_code=503,
                    detail="oidc jwks configuration is missing",
                )
            global _OIDC_JWKS_CLIENT
            if _OIDC_JWKS_CLIENT is None:
                _OIDC_JWKS_CLIENT = PyJWKClient(jwks_url)
            signing_key = _OIDC_JWKS_CLIENT.get_signing_key_from_jwt(token)
            decoded = jwt.decode(token, signing_key.key, **decode_kwargs)
    except HTTPException:
        raise
    except Exception as exc:
        # PyJWT raises many subtypes (InvalidSignatureError, ExpiredSignatureError, etc.)
        # Log class only — the exception message may contain token fragments.
        LOGGER.warning("oidc bearer token rejected: %s", type(exc).__name__)
        # Surface expiry distinctly so observability can separate expired tokens
        # from genuinely invalid ones (drives factory_auth_failures_total reason).
        if type(exc).__name__ == "ExpiredSignatureError":
            raise HTTPException(status_code=401, detail="expired bearer token") from exc
        raise HTTPException(status_code=401, detail="invalid bearer token") from exc

    if not isinstance(decoded, dict):
        raise HTTPException(status_code=401, detail="invalid bearer token")
    if OIDC_STRICT_CLAIMS:
        validate_strict_oidc_claims(
            decoded,
            expected_issuer=OIDC_ISSUER_URL,
            expected_audience=OIDC_AUDIENCE,
            required_tenant=OIDC_REQUIRED_TENANT,
        )
    return decoded


def _require_internal_service_api_key() -> str:
    configured_key = INTERNAL_SERVICE_API_KEY.strip()
    if configured_key:
        return configured_key

    LOGGER.error(
        "INTERNAL_SERVICE_API_KEY is required for internal gateway forwarding when AUTH_MODE=%s",
        AUTH_MODE,
    )
    raise HTTPException(status_code=503, detail="gateway internal auth is not configured")


def _require_operator_access(
    *,
    x_api_key: str | None,
    authorization: str | None,
    required_role: str = "read",
    required_oidc_role: str | None = None,
    enforce_oidc_regardless_of_operator_flag: bool = False,
) -> None:
    if GATEWAY_ADMIN_BYPASS:
        return

    mode = AUTH_MODE

    if mode == "api_key":
        # Operator routes proxy to privileged internal orchestrator endpoints using
        # the gateway's internal key, so the gateway MUST authorize the caller here.
        _require_api_key_role(x_api_key, required_role)
        return

    if not enforce_oidc_regardless_of_operator_flag and not OIDC_ENFORCE_OPERATOR_ROUTES:
        return

    bearer_token = _extract_bearer_token(authorization)
    oidc_role = required_oidc_role or OIDC_OPERATOR_ROLE

    if mode == "hybrid":
        if bearer_token:
            claims = _decode_oidc_token(bearer_token)
            if not _claim_includes_required_role(claims, oidc_role):
                raise HTTPException(
                    status_code=403,
                    detail="insufficient oidc role for operator route",
                )
            return
        if x_api_key:
            _require_api_key_role(x_api_key, required_role)
            return
        raise HTTPException(
            status_code=401,
            detail="authorization bearer token or x-api-key header is required",
        )

    if mode == "oidc":
        if not bearer_token:
            raise HTTPException(status_code=401, detail="authorization bearer token is required")
        claims = _decode_oidc_token(bearer_token)
        if not _claim_includes_required_role(claims, oidc_role):
            raise HTTPException(status_code=403, detail="insufficient oidc role for operator route")
        return

    raise HTTPException(status_code=500, detail="gateway auth mode configuration error")


def _require_admin_access(
    *,
    x_api_key: str | None,
    authorization: str | None,
) -> None:
    _require_operator_access(
        x_api_key=x_api_key,
        authorization=authorization,
        required_role="admin",
        required_oidc_role="admin",
        enforce_oidc_regardless_of_operator_flag=True,
    )


def _require_reader_access(
    *,
    x_api_key: str | None,
    authorization: str | None,
) -> None:
    """Require minimum read authorization for resource-read routes.

    Mission prompts, metadata, and source code must not be world-readable.
    Enforced across all auth modes (api_key validates X-API-Key with `read`
    role; hybrid/oidc validate a bearer token carrying the read role, or an
    X-API-Key in hybrid mode).
    """
    if GATEWAY_ADMIN_BYPASS:
        return

    mode = AUTH_MODE

    if mode == "api_key":
        _require_api_key_role(x_api_key, "read")
        return

    bearer_token = _extract_bearer_token(authorization)

    if mode == "hybrid":
        if bearer_token:
            claims = _decode_oidc_token(bearer_token)
            if not _claim_includes_required_role(claims, "read"):
                raise HTTPException(status_code=403, detail="insufficient oidc role for endpoint")
            return
        if x_api_key:
            _require_api_key_role(x_api_key, "read")
            return
        raise HTTPException(
            status_code=401,
            detail="authorization bearer token or x-api-key header is required",
        )

    if mode == "oidc":
        if not bearer_token:
            raise HTTPException(status_code=401, detail="authorization bearer token is required")
        claims = _decode_oidc_token(bearer_token)
        if not _claim_includes_required_role(claims, "read"):
            raise HTTPException(status_code=403, detail="insufficient oidc role for endpoint")
        return

    raise HTTPException(status_code=500, detail="gateway auth mode configuration error")


_GEMINI_3_MODEL_PATTERN = re.compile(r"^gemini-(?:3(?:\.\d+)?|4(?:\.\d+)?|4-argon)(?:-|$)")


def _configured_cors_origins() -> list[str]:
    return [origin.strip() for origin in CORS_ALLOW_ORIGINS.split(",") if origin.strip()]


def _validate_startup_auth_config() -> None:
    """Fail fast or warn on insecure auth configuration at startup."""
    if AUTH_MODE not in ALLOWED_AUTH_MODES:
        allowed = ", ".join(sorted(ALLOWED_AUTH_MODES))
        raise RuntimeError(f"AUTH_MODE must be one of: {allowed}")

    if ENVIRONMENT == "production" and "*" in _configured_cors_origins():
        raise RuntimeError("CORS_ALLOW_ORIGINS cannot include '*' in production")

    if GATEWAY_ADMIN_BYPASS and ENVIRONMENT == "production":
        raise RuntimeError(
            "GATEWAY_ADMIN_BYPASS=true in production — ALL operator route "
            "authorization would be DISABLED. Set GATEWAY_ADMIN_BYPASS=false."
        )

    if "HS256" in OIDC_ALLOWED_ALGORITHMS:
        LOGGER.warning(
            "OIDC_ALLOWED_ALGORITHMS includes HS256 — algorithm confusion attack "
            "risk (attacker uses the public key as the HMAC secret). Use RS256 only."
        )

    if AUTH_MODE in {"hybrid", "oidc"}:
        if not OIDC_AUDIENCE:
            LOGGER.warning("OIDC_AUDIENCE not set — JWT audience verification disabled")
        if AUTH_MODE == "oidc" and not OIDC_ISSUER_URL:
            raise RuntimeError("OIDC_ISSUER_URL required when AUTH_MODE=oidc")
        if ENVIRONMENT == "production" and not OIDC_ENFORCE_OPERATOR_ROUTES:
            raise RuntimeError(
                "OIDC_ENFORCE_OPERATOR_ROUTES cannot be disabled in production "
                "when AUTH_MODE is hybrid or oidc"
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    _validate_startup_auth_config()

    app.state.redis = None
    app.state.redis_ready = False

    if redis is not None:
        app.state.redis = redis.from_url(REDIS_URL, decode_responses=True)
        try:
            await app.state.redis.ping()
            app.state.redis_ready = True
        except (ConnectionError, TimeoutError, OSError, _RedisConnectionError) as exc:
            LOGGER.warning("redis startup ping failed, marking not ready: %s", exc)
            app.state.redis_ready = False

    yield

    if app.state.redis is not None:
        aclose = getattr(app.state.redis, "aclose", None)
        if callable(aclose):
            await aclose()
        else:
            await app.state.redis.close()


_OPENAPI_TAGS = [
    {
        "name": "system",
        "description": "Liveness, readiness, and Prometheus metrics. Public, unauthenticated.",
    },
    {
        "name": "missions",
        "description": "Mission lifecycle: create, inspect, stream state, and retrieve artifacts.",
    },
    {
        "name": "mission-evidence",
        "description": "Per-mission audit reports, build artifacts, knowledge, and logic nodes.",
    },
    {
        "name": "operations",
        "description": "Operator/console aggregate views across all missions and agents.",
    },
    {
        "name": "builder",
        "description": "Builder and PM authoring endpoints (feature contracts, previews).",
    },
    {"name": "maintenance", "description": "Operator maintenance actions (diagnostics, backups)."},
]

# Paths that are intentionally public (no X-API-Key required). Everything else
# is gated by an api_key dependency in the route body and is documented as such.
_PUBLIC_PATHS = {"/", "/health", "/readyz", "/metrics"}


def _openapi_tag_for_path(path: str) -> str:
    if path in _PUBLIC_PATHS:
        return "system"
    if path.startswith("/v1/operations"):
        return "operations"
    if path.startswith("/v1/maintenance"):
        return "maintenance"
    if path.startswith(("/v1/builder", "/v1/pm")):
        return "builder"
    if path.startswith("/v1/missions") and any(
        path.endswith(suffix) or f"/{suffix}" in path
        for suffix in (
            "audit-reports",
            "audit-artifacts",
            "audit-events",
            "build-artifacts",
            "knowledge",
            "knowledge-graph",
            "logicnodes",
            "token-usage",
            "chain-trace",
            "pod-assignment",
        )
    ):
        return "mission-evidence"
    return "missions"


app = FastAPI(
    title="HolyGrail API Gateway",
    version="0.3.0",
    lifespan=lifespan,
    description=(
        "Public ingress for theFactory (Holy Grail Refinery). Mission, operations, "
        "builder, and maintenance routes require an `X-API-Key` header; system "
        "health/metrics routes are public."
    ),
    openapi_tags=_OPENAPI_TAGS,
)
configure_tracing(app, service_name="api-gateway")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_configured_cors_origins(),
    allow_credentials=False,
    allow_methods=CORS_ALLOW_METHODS,
    allow_headers=CORS_ALLOW_HEADERS,
    expose_headers=CORS_EXPOSE_HEADERS,
)


def _custom_openapi() -> dict[str, Any]:
    """Enrich the generated schema with security, tags, and auth error responses.

    Authentication is enforced inside route bodies via the ``X-API-Key`` header
    dependency rather than FastAPI ``Security`` objects, so the generated schema
    would otherwise show no security requirement and omit 401/403. This hook
    declares the ``api_key`` scheme, applies it to every non-public operation,
    groups operations by tag, and documents the auth failure responses.
    """
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        tags=_OPENAPI_TAGS,
    )
    schema.setdefault("components", {}).setdefault("securitySchemes", {})["api_key"] = {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": "Gateway API key. Role (read/mutate/admin) is derived from the key.",
    }
    auth_responses = {
        "401": {"description": "Missing or invalid X-API-Key header."},
        "403": {"description": "API key lacks the required role for this operation."},
    }
    for path, operations in schema.get("paths", {}).items():
        tag = _openapi_tag_for_path(path)
        is_public = path in _PUBLIC_PATHS
        for method, operation in operations.items():
            if method not in {"get", "post", "put", "delete", "patch"}:
                continue
            operation["tags"] = [tag]
            if not is_public:
                operation["security"] = [{"api_key": []}]
                operation.setdefault("responses", {})
                for code, body in auth_responses.items():
                    operation["responses"].setdefault(code, body)
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi  # type: ignore[method-assign]  # FastAPI's documented override


def _request_correlation_id(request: Request) -> str:
    header = (
        request.headers.get("x-request-id") or request.headers.get("x-correlation-id") or ""
    ).strip()
    if header:
        return header[:128]
    return uuid.uuid4().hex


@app.middleware("http")
async def _request_metrics_and_audit(request: Request, call_next):
    """Combined metrics + structured audit log middleware.

    2026 best practice (OWASP API Security): log every request with
    method, path, status, duration, trace-id, and sanitised identity.
    No secrets or request bodies are logged.
    """
    started = time.perf_counter()
    method = request.method
    status_code = "500"
    trace_id = current_trace_id()
    try:
        response = await call_next(request)
        status_code = str(response.status_code)
        return response
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000
        route = request.scope.get("route")
        path = route.path if route is not None else request.url.path
        REQUEST_COUNTER.labels(method=method, path=path, status_code=status_code).inc()
        REQUEST_LATENCY.labels(method=method, path=path).observe(elapsed_ms / 1000)
        # Structured audit log — no secrets, no bodies
        _client_ip = request.client.host if request.client else "unknown"
        LOGGER.info(
            "audit",
            extra={
                "audit": True,
                "method": method,
                "path": path,
                "status": status_code,
                "duration_ms": round(elapsed_ms, 2),
                "trace_id": trace_id or "",
                "client_ip_hash": hashlib.sha256(_client_ip.encode()).hexdigest()[:16],
            },
        )


@app.middleware("http")
async def _security_hardening_headers(request: Request, call_next):
    """Inject high-integrity enterprise security headers (OWASP 2026)."""
    response = await call_next(request)

    # 2026 Enterprise baseline headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "0"  # Disabled in favor of strict CSP
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "accelerometer=(), camera=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), payment=(), usb=()"
    )
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Embedder-Policy"] = "require-corp"

    # Strict Transport Security (HSTS) if not on plain HTTP dev
    if ENVIRONMENT != "development":
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains; preload"
        )

    return response


def _classify_auth_failure_reason(status_code: int, detail: str) -> str:
    """Map an auth-related HTTP error to a factory_auth_failures_total reason.

    reason = invalid_key | expired_token | insufficient_role | missing_auth
    """
    text = (detail or "").lower()
    if status_code == 403 or "insufficient" in text:
        return "insufficient_role"
    if "expired" in text:
        return "expired_token"
    if "required" in text or "missing" in text:
        return "missing_auth"
    return "invalid_key"


def _route_prefix(path: str) -> str:
    """Collapse a request path to a low-cardinality route prefix label."""
    parts = [p for p in path.split("/") if p]
    if not parts:
        return "/"
    if parts[0] == "v1" and len(parts) >= 2:
        return f"/v1/{parts[1]}"
    return f"/{parts[0]}"


@app.exception_handler(HTTPException)
async def _auth_failure_metrics_handler(request: Request, exc: HTTPException):
    """Record authentication/authorization failures, then delegate to the
    default HTTPException rendering so response behavior is unchanged."""
    if exc.status_code in (401, 403):
        try:
            AUTH_FAILURES_TOTAL.labels(
                reason=_classify_auth_failure_reason(exc.status_code, str(exc.detail)),
                route_prefix=_route_prefix(request.url.path),
            ).inc()
        except Exception:
            LOGGER.warning("failed to record auth failure metric", exc_info=True)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=getattr(exc, "headers", None),
    )


@app.middleware("http")
async def _security_and_rate_limit(request: Request, call_next):
    response: Response
    rate_limit_headers: dict[str, str] = {}
    path = request.url.path
    correlation_id = _request_correlation_id(request)
    request.state.correlation_id = correlation_id
    is_probe = path in {"/health", "/readyz", "/metrics"}
    is_stream = path == "/v1/stream/state"

    is_safe = request.method.upper() in _SAFE_METHODS
    active_limit = API_READ_RATE_LIMIT_PER_MINUTE if is_safe else API_RATE_LIMIT_PER_MINUTE
    if active_limit > 0 and not is_probe and not is_stream:
        redis_client = getattr(app.state, "redis", None)
        redis_ready = bool(getattr(app.state, "redis_ready", False))
        if redis_client is not None and redis_ready:
            try:
                limited, retry_after, remaining = await _check_rate_limit(
                    redis_client,
                    _client_identifier(request),
                    limit=active_limit,
                    bucket="read" if is_safe else "write",
                )
                if limited:
                    return JSONResponse(
                        status_code=429,
                        content={"detail": "rate limit exceeded"},
                        headers={
                            "Retry-After": str(retry_after),
                            "X-RateLimit-Limit": str(active_limit),
                            "X-RateLimit-Remaining": "0",
                            "X-Correlation-Id": correlation_id,
                        },
                    )
                rate_limit_headers = {
                    "X-RateLimit-Limit": str(active_limit),
                    "X-RateLimit-Remaining": str(remaining),
                }
            except (ConnectionError, TimeoutError, OSError, _RedisConnectionError) as exc:
                # resilience: fail-open — request proceeds without rate-limit enforcement
                LOGGER.warning("rate limiter unavailable for %s: %s — failing open", path, exc)

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    )
    if path.endswith("/content"):
        # The media route says how long the browser may keep a clip. Its errors don't.
        response.headers.setdefault("Cache-Control", "no-store")
    else:
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Correlation-Id"] = correlation_id
    trace_id = current_trace_id()
    if trace_id:
        response.headers["X-Trace-Id"] = trace_id
    for key, value in rate_limit_headers.items():
        response.headers[key] = value
    return response


_URL_CREDENTIAL_RE = re.compile(r"(?P<prefix>[a-zA-Z][a-zA-Z0-9+.\-]*://[^:@/]*):[^@/]*@")


def _redact_url_credentials(url: str) -> str:
    """Mask any password embedded in a URL's userinfo so health/diagnostic
    output never leaks secrets (e.g. the Redis connection password)."""
    if not url:
        return url
    return _URL_CREDENTIAL_RE.sub(r"\g<prefix>:***@", url)


def _health_payload(dependency_status: dict[str, bool]) -> dict[str, Any]:
    return {
        "ok": True,
        "service": "api-gateway",
        "orchestrator_url": ORCHESTRATOR_URL,
        "orchestrator_healthy": dependency_status["orchestrator_healthy"],
        "redis_url": _redact_url_credentials(REDIS_URL),
        "redis_healthy": dependency_status["redis_healthy"],
        "intake_stream": INTAKE_STREAM,
        "state_stream": STATE_STREAM,
        "intake_topic": INTAKE_TOPIC,
        "auth_mode": AUTH_MODE,
        "oidc_role_required": OIDC_REQUIRED_ROLE if AUTH_MODE != "api_key" else None,
        "oidc_operator_role_required": (
            OIDC_OPERATOR_ROLE if AUTH_MODE != "api_key" and OIDC_ENFORCE_OPERATOR_ROUTES else None
        ),
        "oidc_enforce_operator_routes": OIDC_ENFORCE_OPERATOR_ROUTES,
    }


app.include_router(
    build_system_router(
        dependency_status_fn=_dependency_status,
        health_payload_fn=_health_payload,
    )
)


@app.get("/v1/stream/state")
async def stream_state_events(
    mission_id: str | None = Query(default=None, min_length=1),
    include_agent_events: bool = Query(default=True),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> StreamingResponse:
    _require_operator_access(
        x_api_key=x_api_key,
        authorization=authorization,
        enforce_oidc_regardless_of_operator_flag=True,
    )

    redis_client = getattr(app.state, "redis", None)
    if redis_client is None:
        raise HTTPException(status_code=503, detail="redis dependency is not installed")
    try:
        app.state.redis_ready = bool(await redis_client.ping())
    except (ConnectionError, TimeoutError, OSError, _RedisConnectionError) as exc:
        app.state.redis_ready = False
        raise HTTPException(status_code=503, detail=f"redis unavailable: {exc}") from exc

    LIVE_STREAM_CONNECTIONS.inc()
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }
    generator = _state_stream_sse_generator(
        redis_client,
        mission_id=mission_id,
        include_agent_events=include_agent_events,
        last_event_id=last_event_id,
    )
    return StreamingResponse(generator, media_type="text/event-stream", headers=headers)


def _create_internal_client(timeout: float = 4.0) -> httpx.AsyncClient:
    if INTERNAL_MTLS_ENABLED:
        ctx = build_mtls_ssl_context(
            ca_cert=INTERNAL_MTLS_CA_CERT,
            client_cert=INTERNAL_MTLS_CLIENT_CERT,
            client_key=INTERNAL_MTLS_CLIENT_KEY,
        )
        if ctx:
            return httpx.AsyncClient(timeout=timeout, verify=ctx)
    return httpx.AsyncClient(timeout=timeout)


STILL_WORKING_DETAIL = (
    "This step is taking longer than the console waits. The studio is still working on it: "
    "reload the page in a few minutes before you start it again."
)


async def _proxy_post_internal(
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    timeout: float = 4.0,
) -> Any:
    internal_key = _require_internal_service_api_key()
    try:
        async with _create_internal_client(timeout=timeout) as client:
            response = await client.post(
                f"{ORCHESTRATOR_URL}{path}",
                json=json_body,
                params=params,
                headers={"x-api-key": internal_key},
            )
    except httpx.ReadTimeout as exc:
        # The step was accepted and goes on in the orchestrator.
        LOGGER.warning("orchestrator did not answer %s within %.0f s", path, timeout)
        raise HTTPException(status_code=504, detail=STILL_WORKING_DETAIL) from exc
    except httpx.RequestError as exc:
        LOGGER.warning("orchestrator internal mutation failed for %s: %s", path, exc)
        raise HTTPException(status_code=502, detail="orchestrator unavailable") from exc
    if response.status_code in {401, 403}:
        raise HTTPException(status_code=502, detail="orchestrator internal auth rejected request")
    if 400 <= response.status_code < 500:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        detail = payload.get("detail") if isinstance(payload, dict) else None
        raise HTTPException(
            status_code=response.status_code,
            detail=detail or "orchestrator rejected request",
        )
    if response.status_code >= 400:
        try:
            payload = response.json()
        except ValueError as exc:
            LOGGER.warning("orchestrator returned non-json error body: %s", exc)
            payload = {}
        detail = payload.get("detail") if isinstance(payload, dict) else None
        raise HTTPException(
            status_code=502,
            detail=detail or "orchestrator internal write failed",
        )
    return response.json()


def _validate_path_identifier(value: str, label: str = "identifier") -> str:
    """Reject path traversal, slashes, or query/fragment characters in proxy path params."""
    candidate = str(value or "")
    if (
        not candidate
        or candidate.startswith(".")
        or ".." in candidate
        or not _SAFE_PATH_IDENTIFIER_RE.fullmatch(candidate)
    ):
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return candidate


def _require_mutation_access(
    *,
    x_api_key: str | None,
    authorization: str | None,
) -> None:
    _require_operator_access(
        x_api_key=x_api_key,
        authorization=authorization,
        required_role="mutate",
        required_oidc_role=OIDC_REQUIRED_ROLE,
        enforce_oidc_regardless_of_operator_flag=True,
    )


def _is_internal_object_store_url(location: str) -> bool:
    """Return True when a redirect target points at the internal object store."""
    parsed = urlparse(location)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    target_host = parsed.hostname.lower()
    target_port = parsed.port or (443 if parsed.scheme == "https" else 80)

    configured = (os.getenv("OBJECT_STORAGE_ENDPOINT") or "").strip()
    if configured:
        cfg_parsed = urlparse(configured)
        cfg_host = (cfg_parsed.hostname or "").lower()
        cfg_port = cfg_parsed.port or (443 if cfg_parsed.scheme == "https" else 80)
        if cfg_host and target_host == cfg_host and target_port == cfg_port:
            return True

    return target_host == "object-store" and target_port == 9000


async def _proxy_get_internal(path: str, *, params: dict[str, Any] | None = None) -> Any:
    internal_key = _require_internal_service_api_key()
    proxy_timeout = max(1.0, float(os.getenv("GATEWAY_INTERNAL_TIMEOUT_SECONDS", "10.0") or 10.0))
    try:
        async with _create_internal_client(timeout=proxy_timeout) as client:
            response = await client.get(
                f"{ORCHESTRATOR_URL}{path}",
                params=params,
                headers={"x-api-key": internal_key},
            )
    except httpx.RequestError as exc:
        LOGGER.warning("orchestrator internal query failed for %s: %s", path, exc)
        raise HTTPException(status_code=502, detail="orchestrator unavailable") from exc
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="resource not found")
    if response.status_code in {401, 403}:
        raise HTTPException(status_code=502, detail="orchestrator internal auth rejected request")
    if 400 <= response.status_code < 500:
        try:
            err_payload = response.json()
        except ValueError:
            err_payload = {}
        detail = err_payload.get("detail") if isinstance(err_payload, dict) else None
        raise HTTPException(
            status_code=response.status_code,
            detail=detail or "orchestrator rejected request",
        )
    if response.status_code >= 500:
        raise HTTPException(status_code=502, detail="orchestrator internal query failed")
    resp_headers = getattr(response, "headers", None) or {}
    if 300 <= response.status_code < 400:
        location = str(resp_headers.get("location") or "").strip()
        if location and _is_internal_object_store_url(location):
            try:
                async with _create_internal_client(timeout=proxy_timeout) as client:
                    obj_resp = await client.get(location, follow_redirects=False)
            except httpx.RequestError as exc:
                LOGGER.warning("object store redirect fetch failed for %s: %s", path, exc)
                raise HTTPException(status_code=502, detail="object store unavailable") from exc
            obj_headers = getattr(obj_resp, "headers", None) or {}
            forward_headers: dict[str, str] = {}
            if "content-disposition" in obj_headers:
                forward_headers["Content-Disposition"] = str(obj_headers["content-disposition"])
            return Response(
                content=getattr(obj_resp, "content", b""),
                status_code=obj_resp.status_code,
                media_type=obj_headers.get("content-type") or "application/octet-stream",
                headers=forward_headers,
            )
        redirect_headers = {"Location": location} if location else {}
        return Response(status_code=response.status_code, headers=redirect_headers)
    content_type = str(resp_headers.get("content-type") or "").lower()
    if content_type and "application/json" not in content_type and hasattr(response, "content"):
        forward_headers = {}
        if "content-disposition" in resp_headers:
            forward_headers["Content-Disposition"] = str(resp_headers["content-disposition"])
        return Response(
            content=response.content,
            status_code=response.status_code,
            media_type=resp_headers.get("content-type"),
            headers=forward_headers,
        )
    if hasattr(response, "content") and not response.content:
        return Response(status_code=response.status_code)
    return response.json()


app.include_router(build_operations_router())
app.include_router(build_productions_router())


@app.post("/v1/maintenance/diagnostics")
async def create_gateway_diagnostics(
    mission_id: str | None = Query(default=None),
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    _require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast(
        "dict[str, Any]",
        await _proxy_post_internal(
            "/internal/maintenance/diagnostics", params={"mission_id": mission_id}
        ),
    )


class RestoreRequest(BaseModel):
    name: str = Field(max_length=100)


@app.get("/v1/maintenance/backups")
async def list_gateway_backups(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    _require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast("dict[str, Any]", await _proxy_get_internal("/internal/maintenance/backups"))


@app.post("/v1/maintenance/backup", status_code=202)
async def trigger_gateway_backup(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    _require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast("dict[str, Any]", await _proxy_post_internal("/internal/maintenance/backup"))


@app.post("/v1/maintenance/restore", status_code=202)
async def trigger_gateway_restore(
    payload: RestoreRequest,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> dict[str, Any]:
    _require_admin_access(x_api_key=x_api_key, authorization=authorization)
    return cast(
        "dict[str, Any]",
        await _proxy_post_internal(
            "/internal/maintenance/restore", json_body={"name": payload.name}
        ),
    )
