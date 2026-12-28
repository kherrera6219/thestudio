"""Who may call the gateway: API keys, OIDC bearer tokens and their roles."""

from __future__ import annotations

import hmac
import logging
from typing import Any

from fastapi import HTTPException

from shared_runtime import audit_identity as identity
from shared_runtime import environments
from shared_runtime.api_error_answers import ApiProblem

from . import caller, settings
from .middleware import OIDC_REQUIRED_TENANT, OIDC_STRICT_CLAIMS, validate_strict_oidc_claims

try:
    import jwt
    from jwt import PyJWKClient
except ModuleNotFoundError:
    jwt = None  # type: ignore[assignment]
    PyJWKClient = None  # type: ignore[assignment,misc]

LOGGER = logging.getLogger(__name__)
_OIDC_JWKS_CLIENT: Any | None = None


def gateway_api_key_roles() -> dict[str, set[str]]:
    """Build the gateway's API-key→roles map from configured keys.

    Mirrors the orchestrator's role model so api_key-mode callers are
    authorized at the gateway instead of being silently elevated with the
    privileged internal service key.
    """
    mapping: dict[str, set[str]] = {}
    if settings.ORCHESTRATOR_ADMIN_API_KEY:
        mapping[settings.ORCHESTRATOR_ADMIN_API_KEY] = {"admin", "mutate", "internal", "read"}
    if settings.INTERNAL_SERVICE_API_KEY.strip():
        mapping.setdefault(
            settings.INTERNAL_SERVICE_API_KEY.strip(), {"worker", "mutate", "internal", "read"}
        )
    if settings.ORCHESTRATOR_READONLY_API_KEY:
        mapping.setdefault(settings.ORCHESTRATOR_READONLY_API_KEY, {"read"})
    for entry in (
        part.strip() for part in settings.ORCHESTRATOR_API_KEYS.split(";") if part.strip()
    ):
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
    for stored_key, roles in gateway_api_key_roles().items():
        if hmac.compare_digest(candidate_bytes, stored_key.encode("utf-8")):
            matched = roles
    return matched


def _key_name(api_key: str) -> str:
    """What the logs call a configured key. The console uses the internal service key."""
    for name, configured in (
        (identity.ADMIN, settings.ORCHESTRATOR_ADMIN_API_KEY),
        (identity.CONSOLE, settings.INTERNAL_SERVICE_API_KEY.strip()),
        (identity.READ_ONLY, settings.ORCHESTRATOR_READONLY_API_KEY),
    ):
        if configured and hmac.compare_digest(api_key.encode(), configured.encode()):
            return name
    return identity.EXTRA


def key_owner(x_api_key: str) -> identity.Actor | None:
    """Whose key this is. None for an unknown key."""
    if _match_gateway_api_key(x_api_key) is None:
        return None
    return identity.Actor(_key_name(x_api_key), identity.key_id(x_api_key))


def note_api_key(x_api_key: str) -> set[str] | None:
    """Match a key and remember whose request this is. None for an unknown key."""
    roles = _match_gateway_api_key(x_api_key)
    owner = key_owner(x_api_key)
    if roles is not None and owner is not None:
        caller.note(owner, roles)
    return roles


def _note_signed_in(claims: dict[str, Any], role: str) -> None:
    """The person as the identity provider names them, as a fingerprint."""
    who = f"{claims.get('iss', '')}|{claims.get('sub', '')}"
    roles = {role} if claim_includes_required_role(claims, role) else set()
    caller.note(identity.Actor(identity.SIGNED_IN, identity.key_id(who)), roles)


def _require_api_key_role(x_api_key: str | None, required_role: str) -> None:
    """Validate ``X-API-Key`` against configured gateway keys for api_key mode.

    Raises 401 if the header is missing or unknown, 403 if the key lacks the
    required role.
    """
    if not x_api_key:
        raise ApiProblem(401, "x-api-key header is required", code="key_missing")
    roles = note_api_key(x_api_key)
    if roles is None:
        raise HTTPException(status_code=401, detail="invalid api key")
    if required_role and required_role not in roles:
        raise HTTPException(status_code=403, detail="insufficient role for endpoint")


def extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.strip().lower() != "bearer":
        return None
    candidate = token.strip()
    return candidate or None


def tokens_from_claim_value(value: Any) -> set[str]:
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


def claim_includes_required_role(claims: dict[str, Any], required_role: str) -> bool:
    required = required_role.strip().lower()
    if not required:
        return True

    tokens: set[str] = set()
    for claim_name in settings.OIDC_ROLE_CLAIMS + settings.OIDC_SCOPE_CLAIMS:
        tokens.update(tokens_from_claim_value(claims.get(claim_name)))

    return required in tokens


def decode_oidc_token(token: str) -> dict[str, Any]:
    if jwt is None:
        raise ApiProblem(
            503, "oidc auth dependencies are unavailable", code="gateway_not_configured"
        )

    decode_kwargs: dict[str, Any] = {
        "algorithms": settings.OIDC_ALLOWED_ALGORITHMS or ["RS256"],
        "leeway": settings.OIDC_LEEWAY_SECONDS,
        "options": {
            "verify_aud": bool(settings.OIDC_AUDIENCE),
            "verify_iss": bool(settings.OIDC_ISSUER_URL),
        },
    }
    if settings.OIDC_AUDIENCE:
        decode_kwargs["audience"] = settings.OIDC_AUDIENCE
    if settings.OIDC_ISSUER_URL:
        decode_kwargs["issuer"] = settings.OIDC_ISSUER_URL

    try:
        if settings.OIDC_SHARED_SECRET:
            decoded = jwt.decode(token, settings.OIDC_SHARED_SECRET, **decode_kwargs)
        else:
            if PyJWKClient is None:
                raise ApiProblem(
                    503, "oidc jwks validation is unavailable", code="gateway_not_configured"
                )
            jwks_url = settings.OIDC_JWKS_URL
            if not jwks_url and settings.OIDC_ISSUER_URL:
                jwks_url = f"{settings.OIDC_ISSUER_URL.rstrip('/')}/.well-known/jwks.json"
            if not jwks_url:
                raise ApiProblem(
                    503, "oidc jwks configuration is missing", code="gateway_not_configured"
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
            raise ApiProblem(401, "expired bearer token", code="sign_in_expired") from exc
        raise HTTPException(status_code=401, detail="invalid bearer token") from exc

    if not isinstance(decoded, dict):
        raise HTTPException(status_code=401, detail="invalid bearer token")
    if OIDC_STRICT_CLAIMS:
        validate_strict_oidc_claims(
            decoded,
            expected_issuer=settings.OIDC_ISSUER_URL,
            expected_audience=settings.OIDC_AUDIENCE,
            required_tenant=OIDC_REQUIRED_TENANT,
        )
    return decoded


def _note_unchecked(x_api_key: str | None) -> None:
    """Nobody is asked for a key here; name the one that came along, if it is known."""
    if not (x_api_key and note_api_key(x_api_key)):
        caller.note(identity.Actor(identity.NO_CHECK), set())


def require_operator_access(
    *,
    x_api_key: str | None,
    authorization: str | None,
    required_role: str = "read",
    required_oidc_role: str | None = None,
    enforce_oidc_regardless_of_operator_flag: bool = False,
) -> None:
    if settings.GATEWAY_ADMIN_BYPASS:
        _note_unchecked(x_api_key)
        return

    mode = settings.AUTH_MODE

    if mode == "api_key":
        # Operator routes proxy to privileged internal orchestrator endpoints using
        # the gateway's internal key, so the gateway MUST authorize the caller here.
        _require_api_key_role(x_api_key, required_role)
        return

    if not enforce_oidc_regardless_of_operator_flag and not settings.OIDC_ENFORCE_OPERATOR_ROUTES:
        _note_unchecked(x_api_key)
        return

    bearer_token = extract_bearer_token(authorization)
    oidc_role = required_oidc_role or settings.OIDC_OPERATOR_ROLE

    if mode == "hybrid":
        if bearer_token:
            claims = decode_oidc_token(bearer_token)
            _note_signed_in(claims, oidc_role)
            if not claim_includes_required_role(claims, oidc_role):
                raise HTTPException(
                    status_code=403,
                    detail="insufficient oidc role for operator route",
                )
            return
        if x_api_key:
            _require_api_key_role(x_api_key, required_role)
            return
        raise ApiProblem(
            401,
            "authorization bearer token or x-api-key header is required",
            code="key_missing",
        )

    if mode == "oidc":
        if not bearer_token:
            raise ApiProblem(401, "authorization bearer token is required", code="key_missing")
        claims = decode_oidc_token(bearer_token)
        _note_signed_in(claims, oidc_role)
        if not claim_includes_required_role(claims, oidc_role):
            raise HTTPException(status_code=403, detail="insufficient oidc role for operator route")
        return

    raise HTTPException(status_code=500, detail="gateway auth mode configuration error")


def require_admin_access(
    *,
    x_api_key: str | None,
    authorization: str | None,
) -> None:
    require_operator_access(
        x_api_key=x_api_key,
        authorization=authorization,
        required_role="admin",
        required_oidc_role="admin",
        enforce_oidc_regardless_of_operator_flag=True,
    )


def validate_startup_auth_config() -> None:
    """Fail fast or warn on insecure auth configuration at startup."""
    if settings.AUTH_MODE not in settings.ALLOWED_AUTH_MODES:
        allowed = ", ".join(sorted(settings.ALLOWED_AUTH_MODES))
        raise RuntimeError(f"AUTH_MODE must be one of: {allowed}")

    if environments.is_strict(settings.ENVIRONMENT) and "*" in settings.configured_cors_origins():
        raise RuntimeError(f"CORS_ALLOW_ORIGINS cannot include '*' in {settings.ENVIRONMENT}")

    if settings.GATEWAY_ADMIN_BYPASS and environments.is_strict(settings.ENVIRONMENT):
        raise RuntimeError(
            f"GATEWAY_ADMIN_BYPASS=true in {settings.ENVIRONMENT} — ALL operator route "
            "authorization would be DISABLED. Set GATEWAY_ADMIN_BYPASS=false."
        )

    if "HS256" in settings.OIDC_ALLOWED_ALGORITHMS:
        LOGGER.warning(
            "OIDC_ALLOWED_ALGORITHMS includes HS256 — algorithm confusion attack "
            "risk (attacker uses the public key as the HMAC secret). Use RS256 only."
        )

    if settings.AUTH_MODE in {"hybrid", "oidc"}:
        if not settings.OIDC_AUDIENCE:
            if environments.is_strict(settings.ENVIRONMENT):
                raise RuntimeError(
                    f"OIDC_AUDIENCE must be set in {settings.ENVIRONMENT} when AUTH_MODE is hybrid "
                    "or oidc: without it a token made for another application is accepted"
                )
            LOGGER.warning("OIDC_AUDIENCE not set — JWT audience verification disabled")
        if settings.AUTH_MODE == "oidc" and not settings.OIDC_ISSUER_URL:
            raise RuntimeError("OIDC_ISSUER_URL required when AUTH_MODE=oidc")
        if (
            environments.is_strict(settings.ENVIRONMENT)
            and not settings.OIDC_ENFORCE_OPERATOR_ROUTES
        ):
            raise RuntimeError(
                f"OIDC_ENFORCE_OPERATOR_ROUTES cannot be disabled in {settings.ENVIRONMENT} "
                "when AUTH_MODE is hybrid or oidc"
            )

    if environments.is_strict(settings.ENVIRONMENT) and not settings.INTERNAL_SERVICE_API_KEY:
        raise RuntimeError(f"INTERNAL_SERVICE_API_KEY must be set in {settings.ENVIRONMENT}")


def require_mutation_access(
    *,
    x_api_key: str | None,
    authorization: str | None,
) -> None:
    require_operator_access(
        x_api_key=x_api_key,
        authorization=authorization,
        required_role="mutate",
        required_oidc_role=settings.OIDC_REQUIRED_ROLE,
        enforce_oidc_regardless_of_operator_flag=True,
    )
