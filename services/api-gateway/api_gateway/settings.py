"""The gateway's settings, read once from the environment when the service starts."""

from __future__ import annotations

import logging
import os

from shared_runtime import known_secrets

ORCHESTRATOR_URL = os.getenv("ORCHESTRATOR_URL", "http://orchestrator:8001")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
INTAKE_STREAM = os.getenv("INTAKE_STREAM", "missions.intake")
STATE_STREAM = os.getenv("STATE_STREAM", "missions.state")
INTAKE_TOPIC = os.getenv("INTAKE_TOPIC", "intake.feature_contract.created")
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
AUTH_MODE = os.getenv("AUTH_MODE", "api_key").strip().lower()
ALLOWED_AUTH_MODES = {"api_key", "hybrid", "oidc"}
if AUTH_MODE not in ALLOWED_AUTH_MODES:
    raise RuntimeError(
        f"Invalid AUTH_MODE '{AUTH_MODE}'. "
        f"Valid values: {', '.join(sorted(ALLOWED_AUTH_MODES))}. "
        "Set AUTH_MODE to a valid value before starting the service."
    )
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
API_RATE_LIMIT_PER_MINUTE = int(os.getenv("API_RATE_LIMIT_PER_MINUTE", "120"))
# Safe (read-only) methods get their own, larger budget. Polling a dashboard is
# not abuse, and counting it against the same allowance as mission creation let
# a single open browser tab 429 every other client. Writes keep the tighter
# limit above -- this separates the buckets, it does not relax the write one.
API_READ_RATE_LIMIT_PER_MINUTE = int(
    os.getenv("API_READ_RATE_LIMIT_PER_MINUTE", str(max(600, API_RATE_LIMIT_PER_MINUTE * 5)))
)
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
known_secrets.refuse_known(
    ENVIRONMENT,
    {
        "REDIS_URL": known_secrets.url_password(REDIS_URL),
        "INTERNAL_SERVICE_API_KEY": INTERNAL_SERVICE_API_KEY,
        "ORCHESTRATOR_ADMIN_API_KEY": ORCHESTRATOR_ADMIN_API_KEY,
        "ORCHESTRATOR_READONLY_API_KEY": ORCHESTRATOR_READONLY_API_KEY,
        "ORCHESTRATOR_API_KEYS": known_secrets.list_keys(ORCHESTRATOR_API_KEYS),
        "OIDC_SHARED_SECRET": OIDC_SHARED_SECRET,
        "RATE_LIMIT_HMAC_KEY": _RATE_LIMIT_HMAC_RAW,
    },
)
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
    "Prefer",
    "X-API-Key",
]
CORS_EXPOSE_HEADERS = [
    "Idempotency-Replayed",
    "Retry-After",
    "X-RateLimit-Limit",
    "X-RateLimit-Remaining",
    "X-Trace-Id",
]


def configured_cors_origins() -> list[str]:
    return [origin.strip() for origin in CORS_ALLOW_ORIGINS.split(",") if origin.strip()]
