import asyncio
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from starlette.requests import Request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api-gateway"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

api_gateway_main = importlib.import_module("api_gateway.main")
gateway_auth = importlib.import_module("api_gateway.auth")
gateway_health = importlib.import_module("api_gateway.health")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_rate_limit = importlib.import_module("api_gateway.rate_limit")
gateway_settings = importlib.import_module("api_gateway.settings")
gateway_stream = importlib.import_module("api_gateway.stream_helpers")
orchestrator_models = importlib.import_module("orchestrator.models")


class _MemoryRedis:
    def __init__(self, *, get_value: Any = None, set_result: Any = True) -> None:
        self.get_value = get_value
        self.set_result = set_result
        self.store: dict[str, str] = {}
        self.set_calls: list[tuple[str, str, int | None, bool]] = []
        self.incr_count = 0
        self.expire_calls: list[tuple[str, int]] = []
        self.deleted: list[str] = []
        self.xadd_calls: list[tuple[str, dict[str, str], int | None, bool]] = []

    async def get(self, key: str) -> Any:
        return self.store.get(key, self.get_value)

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> Any:
        if nx and key in self.store:
            self.set_calls.append((key, value, ex, nx))
            return False
        self.set_calls.append((key, value, ex, nx))
        self.store[key] = value
        return self.set_result

    async def incr(self, _key: str) -> int:
        self.incr_count += 1
        return self.incr_count

    async def expire(self, key: str, seconds: int) -> bool:
        self.expire_calls.append((key, seconds))
        return True

    async def ping(self) -> bool:
        return True

    async def delete(self, key: str) -> int:
        self.deleted.append(key)
        self.store.pop(key, None)
        return 1

    async def xadd(
        self,
        stream: str,
        fields: dict[str, str],
        maxlen: int | None = None,
        approximate: bool = False,
    ) -> str:
        self.xadd_calls.append((stream, fields, maxlen, approximate))
        return f"{len(self.xadd_calls)}-0"

    async def aclose(self) -> None:
        return None


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any = None, *, json_error: bool = False) -> None:
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self) -> Any:
        if self._json_error:
            raise ValueError("invalid json")
        return self._payload


def _request(
    headers: dict[str, str] | None = None,
    *,
    client_host: str | None = "127.0.0.1",
) -> Request:
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "path": "/",
        "headers": [
            (key.lower().encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ],
        "client": (client_host, 1234) if client_host is not None else None,
    }
    return Request(scope)


def test_dependency_status_covers_http_and_redis_failure_paths(monkeypatch) -> None:
    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, _url: str, headers: dict[str, str]) -> _FakeResponse:
            return _FakeResponse(503)

    redis_client = SimpleNamespace(ping=lambda: (_ for _ in ()).throw(RuntimeError("ping failed")))
    monkeypatch.setattr(gateway_proxy.httpx, "AsyncClient", lambda *args, **kwargs: _Client())
    monkeypatch.setitem(api_gateway_main.app.state._state, "redis", redis_client)
    monkeypatch.setitem(api_gateway_main.app.state._state, "redis_ready", True)

    result = asyncio.run(gateway_health.dependency_status(api_gateway_main.app))

    assert result == {
        "orchestrator_healthy": False,
        "database_healthy": False,
        "redis_healthy": False,
    }
    assert api_gateway_main.app.state.redis_ready is False


def test_dependency_status_passes_on_what_the_orchestrator_sees(monkeypatch) -> None:
    async def ping() -> bool:
        return True

    seen = {"db_ready": True, "redis_ready": True}

    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=seen)

    real = httpx.AsyncClient
    monkeypatch.setattr(
        gateway_health.httpx,
        "AsyncClient",
        lambda **_kwargs: real(transport=httpx.MockTransport(answer)),
    )
    monkeypatch.setitem(api_gateway_main.app.state._state, "redis", SimpleNamespace(ping=ping))
    monkeypatch.setitem(api_gateway_main.app.state._state, "redis_ready", False)

    def unhealthy() -> list[str]:
        status = asyncio.run(gateway_health.dependency_status(api_gateway_main.app))
        return [name for name, healthy in status.items() if not healthy]

    assert unhealthy() == []
    seen["db_ready"] = False
    assert unhealthy() == ["database_healthy"]
    seen.update(db_ready=True, redis_ready=False)
    assert unhealthy() == ["redis_healthy"]


@pytest.mark.parametrize("send", ["get_internal", "post_internal"])
def test_a_503_keeps_its_reason_and_its_retry_after(monkeypatch, send) -> None:
    def passed_on(answer: httpx.Response) -> HTTPException:
        monkeypatch.setattr(
            gateway_proxy,
            "create_internal_client",
            lambda timeout, **_: httpx.AsyncClient(
                transport=httpx.MockTransport(lambda _r: answer)
            ),
        )
        with pytest.raises(HTTPException) as caught:
            asyncio.run(getattr(gateway_proxy, send)("/internal/x"))
        return caught.value

    monkeypatch.setattr(gateway_proxy, "require_internal_service_api_key", lambda: "internal")
    away = passed_on(httpx.Response(503, json={"detail": "away"}, headers={"Retry-After": "5"}))
    assert (away.status_code, away.detail, away.headers) == (503, "away", {"Retry-After": "5"})
    bare = passed_on(httpx.Response(503, text="bad gateway"))
    assert (bare.status_code, bare.detail, bare.headers) == (503, "orchestrator unavailable", None)


def test_client_identifier_prefers_api_key_then_forwarded_for_then_unknown(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "ORCHESTRATOR_ADMIN_API_KEY", "the-admin-key")
    monkeypatch.setattr(gateway_settings, "ORCHESTRATOR_API_KEYS", "one=read;two=read")
    found = {
        gateway_rate_limit.client_identifier(_request({"x-api-key": key}))
        for key in ("the-admin-key", "one", "two")
    }
    assert len(found) == 3 and all(name.startswith("api-key:") for name in found)
    assert "the-admin-key" not in str(found)
    # Invented keys all count for the address they come from.
    invented = {
        gateway_rate_limit.client_identifier(_request({"x-api-key": key}, client_host="10.0.0.5"))
        for key in ("guess-1", "guess-2")
    }
    assert invented == {"ip:10.0.0.5"}

    monkeypatch.setattr(gateway_settings, "GATEWAY_TRUST_PROXY_HEADERS", True)
    forwarded = gateway_rate_limit.client_identifier(
        _request({"x-forwarded-for": "198.51.100.12, 203.0.113.8"})
    )
    assert forwarded == "ip:198.51.100.12"

    unknown = gateway_rate_limit.client_identifier(_request({}, client_host=None))
    assert unknown == "ip:unknown"


def test_client_identifier_ignores_forwarded_for_by_default(monkeypatch) -> None:
    # Regression: X-Forwarded-For is caller-supplied and unauthenticated. When
    # honored unconditionally, any anonymous caller could set a fresh random
    # value on every request and trivially bypass IP-based rate limiting.
    # It must only be trusted when an operator explicitly opts in via
    # GATEWAY_TRUST_PROXY_HEADERS (i.e. there is a real reverse proxy in front
    # that overwrites the header before it reaches this service).
    monkeypatch.setattr(gateway_settings, "GATEWAY_TRUST_PROXY_HEADERS", False)
    identifier = gateway_rate_limit.client_identifier(
        _request({"x-forwarded-for": "198.51.100.12"}, client_host="10.0.0.5")
    )
    assert identifier == "ip:10.0.0.5"


def test_check_rate_limit_sets_expiry_and_blocks(monkeypatch) -> None:
    redis_client = _MemoryRedis()
    monkeypatch.setattr(gateway_settings, "API_RATE_LIMIT_PER_MINUTE", 1)
    monkeypatch.setattr(gateway_rate_limit.time, "time", lambda: 120.0)

    blocked, retry_after, remaining = asyncio.run(
        gateway_rate_limit.check_rate_limit(redis_client, "client-a")
    )
    assert blocked is False
    assert retry_after == gateway_settings.RATE_LIMIT_WINDOW_SECONDS
    assert remaining == 0
    assert redis_client.expire_calls

    blocked, retry_after, remaining = asyncio.run(
        gateway_rate_limit.check_rate_limit(redis_client, "client-a")
    )
    assert blocked is True
    assert retry_after == gateway_settings.RATE_LIMIT_WINDOW_SECONDS
    assert remaining == 0


def test_stream_helper_functions_cover_invalid_and_default_paths() -> None:
    assert gateway_stream.parse_stream_json({"ok": True}) == {"ok": True}
    assert gateway_stream.parse_stream_json("{not-json") == {}
    assert gateway_stream.parse_stream_json(json.dumps(["bad"])) == {}
    assert gateway_stream.parse_stream_json(123) == {}

    decoded = gateway_stream.decode_state_stream_event(
        "9-0",
        {
            "payload": "{not-json",
            "envelope": json.dumps({"topic": " mission.topic ", "producer": " gateway "}),
            "event_type": " mission_running ",
            "mission_id": " mission-1 ",
            "state": " verified ",
            "created_at": " 2026-03-04T00:00:00+00:00 ",
        },
    )
    assert decoded["event_type"] == "mission_running"
    assert decoded["mission_id"] == "mission-1"
    assert decoded["state"] == "VERIFIED"
    assert decoded["topic"] == "mission.topic"
    assert decoded["producer"] == "gateway"
    assert decoded["payload"] == {}

    block = gateway_stream.sse_event_block(event_name="state_event", data={"ok": True})
    assert block.startswith("event: state_event\n")
    assert "id:" not in block
    assert gateway_stream.is_stream_event_allowed(
        {"event_type": "AGENT_HEARTBEAT", "mission_id": None},
        mission_id=None,
        include_agent_events=True,
    )


def test_oidc_small_helpers_cover_token_and_claim_branches() -> None:
    assert gateway_auth.extract_bearer_token(None) is None
    assert gateway_auth.extract_bearer_token("Basic token") is None
    assert gateway_auth.extract_bearer_token("Bearer   ") is None
    assert gateway_auth.extract_bearer_token("Bearer abc123") == "abc123"

    assert gateway_auth.tokens_from_claim_value("read, write mutate") == {
        "read",
        "write",
        "mutate",
    }
    assert gateway_auth.tokens_from_claim_value(["Mutate", "", 3]) == {"mutate"}
    assert gateway_auth.tokens_from_claim_value(None) == set()

    assert gateway_auth.claim_includes_required_role({"roles": "mutate"}, "") is True
    assert gateway_auth.claim_includes_required_role({"scope": "mutate observe"}, "mutate")
    assert not gateway_auth.claim_includes_required_role({"roles": "observe"}, "mutate")


def test_decode_oidc_token_covers_missing_dependency_and_jwks_errors(monkeypatch) -> None:
    monkeypatch.setattr(gateway_auth, "jwt", None)
    with pytest.raises(HTTPException, match="dependencies are unavailable"):
        gateway_auth.decode_oidc_token("token")

    monkeypatch.setattr(gateway_auth, "jwt", SimpleNamespace(decode=lambda *args, **kwargs: {}))
    monkeypatch.setattr(gateway_auth, "PyJWKClient", None)
    monkeypatch.setattr(gateway_settings, "OIDC_SHARED_SECRET", "")
    monkeypatch.setattr(gateway_settings, "OIDC_JWKS_URL", "")
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "https://issuer.example")
    with pytest.raises(HTTPException, match="jwks validation is unavailable"):
        gateway_auth.decode_oidc_token("token")


def test_decode_oidc_token_covers_invalid_and_successful_shared_secret_paths(monkeypatch) -> None:
    monkeypatch.setattr(
        gateway_auth,
        "jwt",
        SimpleNamespace(decode=lambda *args, **kwargs: []),
    )
    monkeypatch.setattr(gateway_settings, "OIDC_SHARED_SECRET", "shared-secret")
    monkeypatch.setattr(gateway_settings, "OIDC_AUDIENCE", "")
    monkeypatch.setattr(gateway_settings, "OIDC_ISSUER_URL", "")
    with pytest.raises(HTTPException, match="invalid bearer token"):
        gateway_auth.decode_oidc_token("token")

    def _decode(_token: str, _secret: str, **_kwargs: Any) -> dict[str, Any]:
        return {"sub": "user-1", "roles": ["mutate"]}

    monkeypatch.setattr(gateway_auth, "jwt", SimpleNamespace(decode=_decode))
    decoded = gateway_auth.decode_oidc_token("token")
    assert decoded["sub"] == "user-1"


def test_require_operator_access_covers_hybrid_oidc_and_invalid_modes(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    # Non-api_key mode with operator enforcement disabled is a no-op.
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", False)
    gateway_auth.require_operator_access(x_api_key=None, authorization=None)

    monkeypatch.setattr(gateway_settings, "OIDC_ENFORCE_OPERATOR_ROUTES", True)
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "hybrid")
    monkeypatch.setattr(
        gateway_auth,
        "decode_oidc_token",
        lambda _token: {"roles": ["observe"]},
    )
    monkeypatch.setattr(gateway_auth, "claim_includes_required_role", lambda *_args: False)
    with pytest.raises(HTTPException, match="insufficient oidc role for operator route"):
        gateway_auth.require_operator_access(
            x_api_key=None,
            authorization="Bearer token-1",
        )

    monkeypatch.setattr(gateway_auth, "gateway_api_key_roles", lambda: {"worker-key": {"read"}})
    gateway_auth.require_operator_access(x_api_key="worker-key", authorization=None)

    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "oidc")
    with pytest.raises(HTTPException, match="authorization bearer token is required"):
        gateway_auth.require_operator_access(x_api_key=None, authorization=None)

    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "broken")
    with pytest.raises(HTTPException, match="configuration error"):
        gateway_auth.require_operator_access(x_api_key="worker-key", authorization=None)


def test_proxy_helpers_cover_success_and_error_paths(monkeypatch) -> None:
    class _Client:
        def __init__(self, response: _FakeResponse | None = None, error: Exception | None = None):
            self._response = response
            self._error = error

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, *args: Any, **kwargs: Any) -> _FakeResponse:
            if self._error is not None:
                raise self._error
            assert self._response is not None
            return self._response

        async def post(self, *args: Any, **kwargs: Any) -> _FakeResponse:
            if self._error is not None:
                raise self._error
            assert self._response is not None
            return self._response

    monkeypatch.setattr(
        gateway_proxy,
        "require_internal_service_api_key",
        lambda: "internal-key",
    )
    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(_FakeResponse(200, {"ok": True})),
    )
    assert asyncio.run(gateway_proxy.get_internal("/missions")) == {"ok": True}

    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(_FakeResponse(404, {})),
    )
    with pytest.raises(HTTPException, match="resource not found"):
        asyncio.run(gateway_proxy.get_internal("/missions/missing"))

    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(_FakeResponse(500, {})),
    )
    with pytest.raises(HTTPException, match="query failed"):
        asyncio.run(gateway_proxy.get_internal("/missions/error"))

    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(error=gateway_proxy.httpx.ConnectError("offline")),
    )
    with pytest.raises(HTTPException, match="orchestrator unavailable"):
        asyncio.run(gateway_proxy.get_internal("/missions/offline"))

    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(_FakeResponse(401, {"detail": "forbidden"})),
    )
    with pytest.raises(HTTPException, match="internal auth rejected"):
        asyncio.run(gateway_proxy.get_internal("/internal/thing"))

    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(_FakeResponse(500, {})),
    )
    with pytest.raises(HTTPException, match="internal query failed"):
        asyncio.run(gateway_proxy.get_internal("/internal/thing"))

    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(_FakeResponse(500, {"detail": "bad write"})),
    )
    with pytest.raises(HTTPException, match="bad write"):
        asyncio.run(gateway_proxy.post_internal("/missions", json_body={"a": 1}))

    monkeypatch.setattr(
        gateway_proxy.httpx,
        "AsyncClient",
        lambda *args, **kwargs: _Client(_FakeResponse(200, {"status": "ok"})),
    )
    assert asyncio.run(gateway_proxy.post_internal("/missions", json_body={"a": 1})) == {
        "status": "ok"
    }


def test_proxy_get_internal_handles_302_redirects_and_empty_body(monkeypatch) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    class _RedirectClient:
        def __init__(self, responses: dict[str, Any]) -> None:
            self._responses = responses

        async def __aenter__(self) -> _RedirectClient:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def get(self, url: str, **kwargs: Any) -> Any:
            calls.append((url, kwargs))
            return self._responses[url]

    monkeypatch.setattr(gateway_proxy, "require_internal_service_api_key", lambda: "internal-key")
    monkeypatch.setattr(gateway_settings, "ORCHESTRATOR_URL", "http://orchestrator:8001")

    internal_url = (
        "http://orchestrator:8001/internal/missions/m1/build-artifacts/generated-code-output"
    )
    obj_url = "http://object-store:9000/mission-audit-artifacts/m1/output.json?X-Amz-Signature=abc"
    external_url = "https://cdn.example.com/presigned/output.json"

    # 1. Internal object-store 302 redirect is fetched server-side without JSONDecodeError.
    responses_internal = {
        internal_url: SimpleNamespace(
            status_code=302,
            headers={"location": obj_url},
            content=b"",
            json=lambda: (_ for _ in ()).throw(AssertionError("should not call json() on 302")),
        ),
        obj_url: SimpleNamespace(
            status_code=200,
            headers={
                "content-type": "application/json",
                "content-disposition": 'attachment; filename="output.json"',
            },
            content=b'{"artifact_id":"generated-code-output"}',
        ),
    }
    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout=4.0: _RedirectClient(responses_internal),
    )
    proxied = asyncio.run(
        gateway_proxy.get_internal("/internal/missions/m1/build-artifacts/generated-code-output")
    )
    assert proxied.status_code == 200
    assert proxied.body == b'{"artifact_id":"generated-code-output"}'
    assert proxied.headers.get("content-disposition") == 'attachment; filename="output.json"'
    assert calls[-1][1].get("follow_redirects") is False

    # 2. Non-internal 302 redirect returns 302 with Location header instead of crashing.
    responses_external = {
        internal_url: SimpleNamespace(
            status_code=302,
            headers={"location": external_url},
            content=b"",
            json=lambda: (_ for _ in ()).throw(AssertionError("should not call json() on 302")),
        ),
    }
    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout=4.0: _RedirectClient(responses_external),
    )
    ext_resp = asyncio.run(
        gateway_proxy.get_internal("/internal/missions/m1/build-artifacts/generated-code-output")
    )
    assert ext_resp.status_code == 302
    assert ext_resp.headers.get("location") == external_url

    # 3. Empty 200/204 body returns empty Response instead of JSONDecodeError.
    responses_empty = {
        internal_url: SimpleNamespace(
            status_code=204,
            headers={},
            content=b"",
            json=lambda: (_ for _ in ()).throw(
                AssertionError("should not call json() on empty body")
            ),
        ),
    }
    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout=4.0: _RedirectClient(responses_empty),
    )
    empty_resp = asyncio.run(
        gateway_proxy.get_internal("/internal/missions/m1/build-artifacts/generated-code-output")
    )
    assert empty_resp.status_code == 204
    assert empty_resp.body == b""
