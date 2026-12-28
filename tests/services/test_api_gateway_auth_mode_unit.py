import importlib
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api-gateway"))

api_gateway_main = importlib.import_module("api_gateway.main")
gateway_auth = importlib.import_module("api_gateway.auth")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_settings = importlib.import_module("api_gateway.settings")
api_app = api_gateway_main.app


class _DummyResponse:
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self) -> dict[str, Any]:
        return self._payload


class _FakeAsyncClient:
    captured_headers: list[dict[str, str]] = []

    def __init__(self, timeout: float) -> None:
        self.timeout = timeout

    async def __aenter__(self) -> _FakeAsyncClient:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False

    async def post(
        self,
        url: str,
        json: dict[str, Any],
        headers: dict[str, str],
    ) -> _DummyResponse:
        self.__class__.captured_headers.append(headers)
        return _DummyResponse(200, {"ok": True, "url": url, "payload": json})


def test_extract_bearer_token() -> None:
    assert gateway_auth.extract_bearer_token("Bearer token-1") == "token-1"
    assert gateway_auth.extract_bearer_token("bearer token-2") == "token-2"
    assert gateway_auth.extract_bearer_token("Basic abc") is None
    assert gateway_auth.extract_bearer_token(None) is None


def test_claim_includes_required_role() -> None:
    claims = {"roles": ["read", "mutate"], "scope": "openid profile"}
    assert gateway_auth.claim_includes_required_role(claims, "mutate") is True
    assert gateway_auth.claim_includes_required_role(claims, "admin") is False


def test_require_operator_access_api_key_mode_requires_key(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    # Missing key -> 401
    try:
        gateway_auth.require_operator_access(x_api_key=None, authorization=None)
    except HTTPException as exc:
        assert exc.status_code == 401
    else:
        raise AssertionError("expected HTTPException for missing api key")

    # Unknown key -> 401
    monkeypatch.setattr(gateway_auth, "gateway_api_key_roles", lambda: {"good-key": {"read"}})
    try:
        gateway_auth.require_operator_access(x_api_key="bad-key", authorization=None)
    except HTTPException as exc:
        assert exc.status_code == 401
    else:
        raise AssertionError("expected HTTPException for unknown api key")

    # Valid key with read role -> allowed (no exception)
    gateway_auth.require_operator_access(x_api_key="good-key", authorization=None)


def test_require_operator_access_api_key_mode_bypass(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", True)
    # Bypass short-circuits all auth.
    gateway_auth.require_operator_access(x_api_key=None, authorization=None)


def test_require_operator_access_oidc_mode_requires_bearer(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "oidc")
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "https://issuer.example")
    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", True)
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    with TestClient(api_app):
        try:
            gateway_auth.require_operator_access(x_api_key=None, authorization=None)
        except HTTPException as exc:
            assert exc.status_code == 401
        else:
            raise AssertionError("expected HTTPException for missing bearer token")


def test_require_operator_access_oidc_requires_operator_role(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "oidc")
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "https://issuer.example")
    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", True)
    monkeypatch.setattr(gateway_settings, "OIDC_OPERATOR_ROLE", "observe")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    monkeypatch.setattr(
        gateway_auth,
        "decode_oidc_token",
        lambda _token: {"roles": ["mutate"]},
    )
    with TestClient(api_app):
        try:
            gateway_auth.require_operator_access(
                x_api_key=None,
                authorization="Bearer test-token",
            )
        except HTTPException as exc:
            assert exc.status_code == 403
        else:
            raise AssertionError("expected HTTPException for missing operator role")


def test_require_operator_access_hybrid_allows_api_key(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", True)
    monkeypatch.setattr(gateway_auth, "gateway_api_key_roles", lambda: {"operator-key": {"read"}})
    gateway_auth.require_operator_access(x_api_key="operator-key", authorization=None)


def test_require_operator_access_hybrid_rejects_unknown_api_key(monkeypatch) -> None:
    # Regression: hybrid mode's X-API-Key branch used to grant operator access
    # on ANY non-empty header with zero validation against configured gateway
    # keys, unlike its api_key-mode sibling branch and require_operator_access's
    # own hybrid-mode X-API-Key branch.
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", True)
    monkeypatch.setattr(gateway_auth, "gateway_api_key_roles", lambda: {"good-key": {"read"}})
    try:
        gateway_auth.require_operator_access(x_api_key="not-a-real-key", authorization=None)
    except HTTPException as exc:
        assert exc.status_code == 401
    else:
        raise AssertionError("expected HTTPException for unknown api key in hybrid mode")


@pytest.mark.usefixtures("stand_in_answers")
def test_operations_summary_requires_oidc_operator_role(monkeypatch) -> None:
    async def _fake_proxy_get_internal(_path: str, *, params: dict[str, Any] | None = None) -> Any:
        assert params is None
        return {"ok": True}

    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "oidc")
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "https://issuer.example")
    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", True)
    monkeypatch.setattr(gateway_settings, "OIDC_OPERATOR_ROLE", "observe")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    monkeypatch.setattr(gateway_proxy, "get_internal", _fake_proxy_get_internal)
    with TestClient(api_app) as client:
        unauthorized = client.get("/v1/operations/summary")
        assert unauthorized.status_code == 401

        monkeypatch.setattr(
            gateway_auth,
            "decode_oidc_token",
            lambda _token: {"roles": ["read"]},
        )
        forbidden = client.get(
            "/v1/operations/summary",
            headers={"Authorization": "Bearer test-token"},
        )
        assert forbidden.status_code == 403

        monkeypatch.setattr(
            gateway_auth,
            "decode_oidc_token",
            lambda _token: {"roles": ["observe"]},
        )
        allowed = client.get(
            "/v1/operations/summary",
            headers={"Authorization": "Bearer test-token"},
        )
        assert allowed.status_code == 200
        assert allowed.json()["ok"] is True


def test_validate_startup_auth_config_oidc_requires_issuer(monkeypatch) -> None:
    # H-2: oidc mode without an issuer must fail startup.
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "oidc")
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "")
    try:
        gateway_auth.validate_startup_auth_config()
    except RuntimeError as exc:
        assert "OIDC_ISSUER_URL" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for missing OIDC_ISSUER_URL in oidc mode")


def test_validate_startup_auth_config_hybrid_missing_audience_ok(monkeypatch) -> None:
    # H-2: hybrid mode without audience only warns (does not fail).
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(gateway_settings, "OIDC_AUDIENCE", "")
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "")
    gateway_auth.validate_startup_auth_config()


def test_validate_startup_auth_config_rejects_invalid_auth_mode(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "broken")
    try:
        gateway_auth.validate_startup_auth_config()
    except RuntimeError as exc:
        assert "AUTH_MODE" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for invalid AUTH_MODE")


def test_validate_startup_auth_config_rejects_wildcard_cors_in_production(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(gateway_settings, "CORS_ALLOW_ORIGINS", "https://app.example,*")
    try:
        gateway_auth.validate_startup_auth_config()
    except RuntimeError as exc:
        assert "CORS_ALLOW_ORIGINS" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for wildcard CORS in production")


def test_validate_startup_auth_config_rejects_admin_bypass_in_production(monkeypatch) -> None:
    # Regression: GATEWAY_ADMIN_BYPASS=true in production used to only log a
    # warning while leaving all operator route authorization disabled — it
    # must fail fast at startup like the adjacent CORS-wildcard check.
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(gateway_settings, "CORS_ALLOW_ORIGINS", "https://app.example")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", True)
    try:
        gateway_auth.validate_startup_auth_config()
    except RuntimeError as exc:
        assert "GATEWAY_ADMIN_BYPASS" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for GATEWAY_ADMIN_BYPASS=true in production")


def test_validate_startup_auth_config_allows_admin_bypass_outside_production(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", True)
    gateway_auth.validate_startup_auth_config()


@pytest.mark.usefixtures("stand_in_answers")
def test_maintenance_routes_proxy_call_signatures(monkeypatch) -> None:
    # H-3: diagnostics passed params=, backup omitted json_body — both raised TypeError.
    captured: list[tuple[str, dict[str, Any] | None, dict[str, Any] | None]] = []

    async def _fake_post_internal(path, *, json_body=None, params=None, timeout=4.0):
        captured.append((path, json_body, params))
        return {"ok": True}

    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", True)
    monkeypatch.setattr(gateway_proxy, "post_internal", _fake_post_internal)

    with TestClient(api_app) as client:
        diag = client.post("/v1/maintenance/diagnostics")
        assert diag.status_code == 200
        backup = client.post("/v1/maintenance/backup")
        assert backup.status_code == 202
        restore = client.post("/v1/maintenance/restore", json={"name": "studio-backup-x"})
        assert restore.status_code == 202

    paths = [c[0] for c in captured]
    assert "/internal/maintenance/diagnostics" in paths
    assert "/internal/maintenance/backup" in paths
    assert ("/internal/maintenance/restore", {"name": "studio-backup-x"}, None) in captured


def test_read_and_write_rate_limits_use_separate_buckets() -> None:
    """A polling dashboard must not be able to starve mission creation.

    Mission Control issues ~13 read requests per poll cycle on the same
    credential everything else uses. Against one shared 120/min budget that
    exhausted the allowance and mission creation returned 429 -- an open browser
    tab denying service to every other client, including the live test suite.
    """
    from api_gateway import rate_limit

    assert (
        gateway_settings.API_READ_RATE_LIMIT_PER_MINUTE > gateway_settings.API_RATE_LIMIT_PER_MINUTE
    ), "read budget must exceed the write budget or polling still starves writes"
    assert "GET" in rate_limit.SAFE_METHODS
    assert "POST" not in rate_limit.SAFE_METHODS, (
        "mission creation must stay on the tighter write budget"
    )


def test_rate_limit_bucket_is_part_of_the_redis_key() -> None:
    """Separate limits are meaningless if both increment the same counter."""
    import asyncio

    from api_gateway import rate_limit

    keys: list[str] = []

    class _Redis:
        async def incr(self, key: str) -> int:
            keys.append(key)
            return 1

        async def expire(self, key: str, ttl: int) -> None:
            return None

    async def _exercise() -> None:
        await rate_limit.check_rate_limit(_Redis(), "same-caller", limit=10, bucket="read")
        await rate_limit.check_rate_limit(_Redis(), "same-caller", limit=10, bucket="write")

    asyncio.run(_exercise())
    assert len(keys) == 2 and keys[0] != keys[1], keys


def test_validate_startup_auth_config_rejects_disabled_oidc_operator_routes_in_production(
    monkeypatch,
) -> None:
    """F5: Production hybrid/oidc modes cannot disable OIDC_ENFORCE_OPERATOR_ROUTES."""
    monkeypatch.setattr(gateway_settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(gateway_settings, "CORS_ALLOW_ORIGINS", "https://app.example")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "https://issuer.example")
    monkeypatch.setattr(gateway_settings, "OIDC_AUDIENCE", "thestudio")
    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", False)

    for mode in ("hybrid", "oidc"):
        monkeypatch.setattr(gateway_settings, "AUTH_MODE", mode)
        with pytest.raises(RuntimeError, match="OIDC_ENFORCE_OPERATOR_ROUTES"):
            gateway_auth.validate_startup_auth_config()
