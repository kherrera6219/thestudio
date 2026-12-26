"""
middleware.py — Enterprise OIDC claims validation and mTLS transport security.
"""

from __future__ import annotations

import logging
import ssl
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from shared_runtime import config

LOGGER = logging.getLogger("api_gateway.middleware")

OIDC_STRICT_CLAIMS = config.flag("OIDC_STRICT_CLAIMS")
OIDC_REQUIRED_TENANT = config.text("OIDC_REQUIRED_TENANT")

INTERNAL_MTLS_ENABLED = config.flag("INTERNAL_MTLS_ENABLED")
INTERNAL_MTLS_CA_CERT = config.text("INTERNAL_MTLS_CA_CERT")
INTERNAL_MTLS_CLIENT_CERT = config.text("INTERNAL_MTLS_CLIENT_CERT")
INTERNAL_MTLS_CLIENT_KEY = config.text("INTERNAL_MTLS_CLIENT_KEY")


def _check_issuer(claims: dict[str, Any], expected: str) -> None:
    issuer = claims.get("iss")
    if not issuer or str(issuer).rstrip("/") != str(expected).rstrip("/"):
        raise HTTPException(status_code=401, detail="oidc token 'iss' (issuer) mismatch")


def _check_audience(claims: dict[str, Any], expected: str) -> None:
    audience = claims.get("aud")
    if not audience:
        raise HTTPException(status_code=401, detail="oidc token missing 'aud' (audience) claim")
    fits = expected in audience if isinstance(audience, list) else str(audience) == str(expected)
    if not fits:
        raise HTTPException(status_code=401, detail="oidc token audience unauthorized")


def _check_tenant(claims: dict[str, Any], expected: str) -> None:
    tenant = claims.get("tenant_id") or claims.get("tid") or claims.get("tenant")
    if not tenant or str(tenant) != str(expected):
        raise HTTPException(status_code=403, detail="oidc token unauthorized for target tenant")


def _has_role(claims: dict[str, Any], role: str) -> bool:
    """Whether a list of roles or groups, Keycloak's realm roles, or the scope names the role."""
    realm_access = claims.get("realm_access")
    lists = [claims.get(key) for key in ("roles", "groups", "cognito:groups")]
    if isinstance(realm_access, dict):
        lists.append(realm_access.get("roles"))
    if any(isinstance(names, (list, tuple, set)) and role in names for names in lists):
        return True
    scope = claims.get("scope", "")
    return isinstance(scope, str) and role in scope.split()


def validate_strict_oidc_claims(
    claims: dict[str, Any],
    *,
    required_role: str | None = None,
    expected_issuer: str | None = None,
    expected_audience: str | None = None,
    required_tenant: str | None = None,
) -> dict[str, Any]:
    """Strictly validate standard enterprise OIDC claims (RFC 7519, NIST SP 800-218).

    Validates:
      - 'sub': Subject must exist, be a non-empty string.
      - 'iss': Issuer must match expected_issuer if provided.
      - 'aud': Audience must match or contain expected_audience if provided.
      - 'roles': If required_role is provided, checks roles across standard
                 claims: 'roles', 'groups', 'realm_access.roles' or 'scope'.
      - 'tenant': If required_tenant is provided (or configured), checks 'tenant_id', 'tid', or 'tenant'.
    """
    sub = claims.get("sub")
    if not sub or not isinstance(sub, str) or not sub.strip():
        raise HTTPException(
            status_code=401, detail="oidc token missing valid 'sub' (subject) claim"
        )
    if expected_issuer:
        _check_issuer(claims, expected_issuer)
    if expected_audience:
        _check_audience(claims, expected_audience)
    tenant = required_tenant or OIDC_REQUIRED_TENANT
    if tenant:
        _check_tenant(claims, tenant)
    if required_role and not _has_role(claims, required_role):
        raise HTTPException(
            status_code=403, detail=f"insufficient permissions: missing '{required_role}' role"
        )
    return claims


def build_mtls_ssl_context(
    *,
    ca_cert: str | None = None,
    client_cert: str | None = None,
    client_key: str | None = None,
) -> ssl.SSLContext | None:
    """Construct a Mutual TLS (mTLS) SSLContext for secure inter-service communication."""
    ca_path = ca_cert or INTERNAL_MTLS_CA_CERT
    cert_path = client_cert or INTERNAL_MTLS_CLIENT_CERT
    key_path = client_key or INTERNAL_MTLS_CLIENT_KEY

    if not ca_path and not cert_path:
        return None

    if not ca_path or not Path(ca_path).is_file():
        raise ValueError(f"mTLS CA certificate not found: {ca_path}")
    if not cert_path or not Path(cert_path).is_file():
        raise ValueError(f"mTLS client certificate not found: {cert_path}")
    if not key_path or not Path(key_path).is_file():
        raise ValueError(f"mTLS client private key not found: {key_path}")

    ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=ca_path)
    ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx
