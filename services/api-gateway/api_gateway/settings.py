"""The gateway's settings, read once when the service starts."""

from __future__ import annotations

import logging

from shared_runtime import config, environments, known_secrets

ORCHESTRATOR_URL = config.text("ORCHESTRATOR_URL")
REDIS_URL = config.text("REDIS_URL")
INTAKE_STREAM = config.text("INTAKE_STREAM")
STATE_STREAM = config.text("STATE_STREAM")
INTAKE_TOPIC = config.text("INTAKE_TOPIC")
CORS_ALLOW_ORIGINS = config.text("CORS_ALLOW_ORIGINS")
INTERNAL_SERVICE_API_KEY = config.text("INTERNAL_SERVICE_API_KEY")
# Gateway-side API key registry used to authorize callers in api_key mode.
# Mirrors the orchestrator's role model so the gateway never elevates anonymous
# callers with its own privileged INTERNAL_SERVICE_API_KEY.
#   ORCHESTRATOR_ADMIN_API_KEY    -> {admin, mutate, internal, read}
#   ORCHESTRATOR_READONLY_API_KEY -> {read}
#   ORCHESTRATOR_API_KEYS         -> "key=role1,role2;otherkey=role3"
ORCHESTRATOR_ADMIN_API_KEY = config.text("ORCHESTRATOR_ADMIN_API_KEY")
ORCHESTRATOR_READONLY_API_KEY = config.text("ORCHESTRATOR_READONLY_API_KEY")
ORCHESTRATOR_API_KEYS = config.text("ORCHESTRATOR_API_KEYS")
ENVIRONMENT = environments.current()
AUTH_MODE = config.text("AUTH_MODE").lower()
ALLOWED_AUTH_MODES = {"api_key", "hybrid", "oidc"}
if AUTH_MODE not in ALLOWED_AUTH_MODES:
    raise RuntimeError(
        f"Invalid AUTH_MODE '{AUTH_MODE}'. "
        f"Valid values: {', '.join(sorted(ALLOWED_AUTH_MODES))}. "
        "Set AUTH_MODE to a valid value before starting the service."
    )
OIDC_ISSUER_URL = config.text("OIDC_ISSUER_URL")
OIDC_AUDIENCE = config.text("OIDC_AUDIENCE")
OIDC_JWKS_URL = config.text("OIDC_JWKS_URL")
OIDC_SHARED_SECRET = config.text("OIDC_SHARED_SECRET")
OIDC_REQUIRED_ROLE = config.text("OIDC_REQUIRED_ROLE").lower()
OIDC_OPERATOR_ROLE = config.text("OIDC_OPERATOR_ROLE").lower()
OIDC_ENFORCE_OPERATOR_ROUTES = config.flag("OIDC_ENFORCE_OPERATOR_ROUTES")
# DANGER: when true, ALL operator-route authorization is disabled. Defaults to "false";
# set true only for local dev debugging. A startup warning is logged if enabled in production.
GATEWAY_ADMIN_BYPASS: bool = config.flag("GATEWAY_ADMIN_BYPASS")
OIDC_ROLE_CLAIMS = tuple(
    claim.strip() for claim in config.text("OIDC_ROLE_CLAIMS").split(",") if claim.strip()
)
OIDC_SCOPE_CLAIMS = tuple(
    claim.strip() for claim in config.text("OIDC_SCOPE_CLAIMS").split(",") if claim.strip()
)
OIDC_ALLOWED_ALGORITHMS = [
    algorithm.strip()
    for algorithm in config.text("OIDC_ALLOWED_ALGORITHMS").split(",")
    if algorithm.strip()
] or ["RS256"]
OIDC_LEEWAY_SECONDS = config.number("OIDC_LEEWAY_SECONDS")
API_RATE_LIMIT_PER_MINUTE = config.integer("API_RATE_LIMIT_PER_MINUTE")
# Safe (read-only) methods get their own, larger budget. Polling a dashboard is
# not abuse, and counting it against the same allowance as creating a production let
# a single open browser tab 429 every other client. Writes keep the tighter
# limit above -- this separates the buckets, it does not relax the write one.
API_READ_RATE_LIMIT_PER_MINUTE = config.integer(
    "API_READ_RATE_LIMIT_PER_MINUTE", default=max(600, API_RATE_LIMIT_PER_MINUTE * 5)
)
RATE_LIMIT_WINDOW_SECONDS = config.integer("RATE_LIMIT_WINDOW_SECONDS")
RATE_LIMIT_KEY_PREFIX = "ratelimit:api-gateway"
_RATE_LIMIT_HMAC_RAW = config.text("RATE_LIMIT_HMAC_KEY")
if not _RATE_LIMIT_HMAC_RAW:
    if environments.is_strict(ENVIRONMENT):
        raise RuntimeError(
            f"RATE_LIMIT_HMAC_KEY must be set explicitly in {ENVIRONMENT}. "
            "The previous default 'ratelimit-default' is a well-known pepper."
        )
    _RATE_LIMIT_HMAC_RAW = "ratelimit-default"
    logging.getLogger(__name__).warning(
        "RATE_LIMIT_HMAC_KEY is unset; using the well-known development default. "
        "Set an explicit key before any non-local deployment."
    )
elif environments.is_strict(ENVIRONMENT) and _RATE_LIMIT_HMAC_RAW == "ratelimit-default":
    raise RuntimeError(
        f"RATE_LIMIT_HMAC_KEY must not be the well-known 'ratelimit-default' in {ENVIRONMENT}."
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
GATEWAY_TRUST_PROXY_HEADERS = config.flag("GATEWAY_TRUST_PROXY_HEADERS")
LIVE_STREAM_BLOCK_MS = config.integer("LIVE_STREAM_BLOCK_MS")
LIVE_STREAM_KEEPALIVE_SECONDS = config.number("LIVE_STREAM_KEEPALIVE_SECONDS")
LIVE_STREAM_COUNT = config.integer("LIVE_STREAM_COUNT")
CORS_ALLOW_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
CORS_ALLOW_HEADERS = [
    "Accept",
    "Authorization",
    "Content-Type",
    "Idempotency-Key",
    "Prefer",
    "X-API-Key",
    "X-Request-Id",
]
CORS_EXPOSE_HEADERS = [
    "Idempotency-Replayed",
    "Retry-After",
    "X-Correlation-Id",
    "X-RateLimit-Limit",
    "X-RateLimit-Remaining",
    "X-Trace-Id",
]


def configured_cors_origins() -> list[str]:
    return [origin.strip() for origin in CORS_ALLOW_ORIGINS.split(",") if origin.strip()]
