"""Gateway routes for the studio player (build-out PR 7)."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api-gateway"))

gateway = importlib.import_module("api_gateway.main")
gateway_auth = importlib.import_module("api_gateway.auth")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_settings = importlib.import_module("api_gateway.settings")


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", True)
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_proxy, "require_internal_service_api_key", lambda: "internal")
    calls: list[tuple[str, str, Any]] = []

    async def fake_get(path: str, *, params: dict[str, Any] | None = None) -> Any:
        calls.append(("GET", path, params))
        return {"path": path}

    async def fake_post(path: str, *, json_body=None, params=None, timeout=4.0) -> Any:
        calls.append(("POST", path, json_body))
        return {"status": "delivered"}

    monkeypatch.setattr(gateway_proxy, "get_internal", fake_get)
    monkeypatch.setattr(gateway_proxy, "post_internal", fake_post)
    with TestClient(gateway.app) as client:
        yield client, calls


@pytest.mark.usefixtures("stand_in_answers")
def test_read_and_review_routes(api) -> None:
    client, calls = api
    assert client.get("/v1/productions?status=in_review&limit=5").status_code == 200
    assert calls[-1] == ("GET", "/internal/productions", {"limit": 5, "status": "in_review"})
    client.get("/v1/productions")
    assert calls[-1][2] == {"limit": 50}
    assert client.get("/v1/productions/prod-1").json() == {"path": "/internal/productions/prod-1"}
    client.get("/v1/productions/prod-1/masters")
    assert calls[-1][1] == "/internal/productions/prod-1/masters"
    assert client.get("/v1/productions/bad.id/masters").status_code == 400
    client.get("/v1/productions/prod-1/masters/a1/provenance")
    assert calls[-1][1] == "/internal/productions/prod-1/masters/a1/provenance"
    done = client.post("/v1/productions/prod-1/review", json={"decision": "approve"})
    assert done.status_code == 200
    assert calls[-1] == (
        "POST",
        "/internal/productions/prod-1/review",
        {"decision": "approve", "notes": "", "master_asset_id": None},
    )
    assert client.post("/v1/productions/prod-1/review", json={"decision": "x"}).status_code == 422


def test_asset_content_proxy(api, monkeypatch) -> None:
    client, _ = api
    answers = {
        "a1": httpx.Response(200, content=b"....ftyp", headers={"content-type": "video/mp4"}),
        "a2": httpx.Response(404, json={"detail": "asset not found"}),
        "a3": httpx.Response(503, json={"detail": "down"}, headers={"Retry-After": "5"}),
        "a5": httpx.Response(206, content=b"ft", headers={"content-range": "bytes 4-5/8"}),
        "a6": httpx.Response(416, headers={"content-range": "bytes */8"}),
    }
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "a4" in request.url.path:
            raise httpx.ConnectError("refused")
        return answers[request.url.path.split("/")[-2]]

    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout, **_: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    ok = client.get("/v1/productions/p1/assets/a1/content")
    assert ok.status_code == 200 and ok.content == b"....ftyp"
    assert ok.headers["content-type"] == "video/mp4" and seen[0].headers["x-api-key"] == "internal"
    assert ok.headers["accept-ranges"] == "bytes"
    assert ok.headers["cache-control"] == "private, max-age=300"
    # The range is passed on, so only the part the player needs is read.
    part = client.get("/v1/productions/p1/assets/a5/content", headers={"Range": "bytes=4-5"})
    assert seen[-1].headers["range"] == "bytes=4-5"
    assert part.status_code == 206 and part.content == b"ft"
    assert part.headers["content-range"] == "bytes 4-5/8"
    late = client.get("/v1/productions/p1/assets/a6/content", headers={"Range": "bytes=8-"})
    assert late.status_code == 416 and late.headers["content-range"] == "bytes */8"
    gone = client.get("/v1/productions/p1/assets/a2/content")
    assert gone.headers["cache-control"] == "no-store"
    assert client.get("/v1/productions/p1/assets/a2/content").status_code == 404
    away = client.get("/v1/productions/p1/assets/a3/content")
    assert away.status_code == 503 and away.json()["detail"] == "down"
    assert away.headers["retry-after"] == "5"
    assert client.get("/v1/productions/p1/assets/a4/content").status_code == 502


@pytest.mark.usefixtures("stand_in_answers")
def test_console_production_steps(api) -> None:
    """Build-out PR 9: every step the console runs goes to the matching orchestrator route."""
    client, calls = api
    vault = {"GEMINI_API_KEY": "sk-secret-value"}
    created = client.post("/v1/productions", json={"title": "Paper Boat"})
    assert created.status_code == 201
    assert calls[-1] == (
        "POST",
        "/internal/productions",
        {"title": "Paper Boat", "tier": "short", "brief": {}},
    )
    assert client.post("/v1/productions", json={"title": ""}).status_code == 422

    client.post(
        "/v1/productions/p1/producer",
        json={"message": "a boat", "answers": {"tone": "warm"}, "vault": vault},
    )
    assert calls[-1] == (
        "POST",
        "/internal/productions/p1/producer",
        {"vault": vault, "message": "a boat", "history": [], "answers": {"tone": "warm"}},
    )
    client.post("/v1/productions/p1/rights-review", json={"vault": vault})
    assert calls[-1] == ("POST", "/internal/productions/p1/rights-review", {"vault": vault})
    client.post("/v1/productions/p1/lock-brief", json={"cost_cap_usd": 20})
    assert calls[-1] == (
        "POST",
        "/internal/productions/p1/lock-brief",
        {"cost_cap_usd": 20.0},
    )
    client.post(
        "/v1/productions/p1/lock-brief",
        json={"cost_cap_usd": 20, "rights_override_note": "original story"},
    )
    assert calls[-1][2]["rights_override_note"] == "original story"
    assert (
        client.post("/v1/productions/p1/lock-brief", json={"cost_cap_usd": -1}).status_code == 422
    )
    client.post("/v1/productions/p1/script", json={})
    assert calls[-1] == ("POST", "/internal/productions/p1/script", {"vault": {}, "notes": ""})
    client.post("/v1/productions/p1/approve-estimate", json={"cost_cap_usd": 25})
    assert calls[-1] == (
        "POST",
        "/internal/productions/p1/approve-estimate",
        {"cost_cap_usd": 25.0},
    )
    assert (
        client.post("/v1/productions/p1/approve-estimate", json={"cost_cap_usd": 0}).status_code
        == 422
    )
    started = client.post("/v1/productions/p1/produce", json={"vault": vault})
    assert started.status_code == 202
    assert calls[-1] == (
        "POST",
        "/internal/productions/p1/produce",
        {
            "vault": vault,
            "redo_references": [],
            "film_without": [],
            "use_pictures": [],
            "wait": False,
        },
    )
    client.post("/v1/productions/p1/produce", json={"redo_references": ["character:pip"]})
    assert calls[-1][2]["redo_references"] == ["character:pip"]
    assert client.post("/v1/productions/bad.id/produce", json={}).status_code == 400
    for body, now in (({}, False), ({"now": True}, True)):
        assert client.post("/v1/productions/p1/stop", json=body).status_code == 200
        assert calls[-1] == ("POST", "/internal/productions/p1/stop", {"now": now})


@pytest.mark.usefixtures("stand_in_answers")
def test_console_read_routes(api) -> None:
    client, calls = api
    client.get("/v1/productions/p1/produce")
    assert calls[-1] == ("GET", "/internal/productions/p1/produce", None)
    client.get("/v1/productions/p1/assets")
    assert calls[-1] == ("GET", "/internal/productions/p1/assets", None)
    client.get("/v1/productions/p1/assets?kind=video")
    assert calls[-1] == ("GET", "/internal/productions/p1/assets", {"kind": "video"})
    client.get("/v1/productions/p1/assets?kind=video&limit=1000")
    assert calls[-1][2] == {"kind": "video", "limit": 1000}
    assert client.get("/v1/productions/p1/assets?limit=1001").status_code == 422
    for public, internal in (
        ("/v1/studio/spend", "/internal/studio/spend"),
        ("/v1/studio/providers", "/internal/studio/providers"),
        ("/v1/studio/benchmark", "/internal/studio/benchmark"),
    ):
        assert client.get(public).status_code == 200
        assert calls[-1] == ("GET", internal, None)
    client.post("/v1/studio/benchmark", json={"label": "nightly"})
    assert calls[-1] == ("POST", "/internal/studio/benchmark", {"vault": {}, "label": "nightly"})
    assert client.get("/v1/productions/p1/acts").status_code == 200
    assert calls[-1] == ("GET", "/internal/productions/p1/acts", None)
    client.post("/v1/productions/p1/acts/2/review", json={"decision": "approve"})
    assert calls[-1] == (
        "POST",
        "/internal/productions/p1/acts/2/review",
        {"decision": "approve", "notes": ""},
    )
    assert (
        client.post("/v1/productions/p1/acts/0/review", json={"decision": "approve"}).status_code
        == 422
    )
    assert client.get("/v1/productions/p1/changes").status_code == 200
    client.post("/v1/productions/p1/changes", json={"notes": "darker", "vault": {"k": "v"}})
    assert calls[-1][1] == "/internal/productions/p1/changes"
    assert client.post("/v1/productions/p1/apply-changes", json={}).status_code == 422
    client.post("/v1/productions/p1/apply-changes", json={"plan_id": "c", "items": []})
    assert calls[-1][1] == "/internal/productions/p1/apply-changes"
    client.post("/v1/productions/p1/cleanup", json={})
    assert calls[-1] == ("POST", "/internal/productions/p1/cleanup", {"dry_run": True})
    assert client.get("/v1/productions/p1/bible").status_code == 200
    assert calls[-1] == ("GET", "/internal/productions/p1/bible", None)
    assert client.get("/v1/productions/p1/status-sheet").status_code == 200
    assert calls[-1] == ("GET", "/internal/productions/p1/status-sheet", None)
    assert client.get("/v1/productions/p1/creative-record").status_code == 200
    assert calls[-1] == ("GET", "/internal/productions/p1/creative-record", None)
    client.get("/v1/studio/references", params={"q": "pip", "kind": "character"})
    assert calls[-1] == (
        "GET",
        "/internal/studio/references",
        {"limit": 20, "q": "pip", "kind": "character"},
    )


@pytest.mark.usefixtures("stand_in_answers")
def test_least_privilege_and_rate_limit(monkeypatch) -> None:
    """A read key can't start model-backed steps, maintenance needs admin, and the
    per-key rate limit still applies to studio routes (moved from the mission tests)."""
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(
        gateway_auth,
        "gateway_api_key_roles",
        lambda: {
            "read-key": {"read"},
            "mutate-key": {"mutate", "read"},
            "admin-key": {"admin", "mutate", "read"},
        },
    )

    async def fake_post(path: str, *, json_body=None, params=None, timeout=4.0) -> Any:
        return {"ok": True, "path": path}

    monkeypatch.setattr(gateway_proxy, "post_internal", fake_post)
    with TestClient(gateway.app) as client:
        assert (
            client.post(
                "/v1/productions", json={"title": "x"}, headers={"x-api-key": "read-key"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/productions", json={"title": "x"}, headers={"x-api-key": "mutate-key"}
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/v1/productions/p1/stop", json={}, headers={"x-api-key": "read-key"}
            ).status_code
            == 403
        )
        assert (
            client.post("/v1/maintenance/backup", headers={"x-api-key": "mutate-key"}).status_code
            == 403
        )
        assert (
            client.post("/v1/maintenance/backup", headers={"x-api-key": "admin-key"}).status_code
            == 202
        )

    monkeypatch.setattr(gateway_settings, "API_RATE_LIMIT_PER_MINUTE", 1)
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", True)

    class _Redis:
        def __init__(self) -> None:
            self.counts: dict[str, int] = {}

        async def incr(self, key: str) -> int:
            self.counts[key] = self.counts.get(key, 0) + 1
            return self.counts[key]

        async def expire(self, *_: Any, **__: Any) -> bool:
            return True

        async def ping(self) -> bool:
            return True

        async def close(self) -> None:
            return None

        aclose = close

    with TestClient(gateway.app) as client:
        gateway.app.state.redis = _Redis()
        gateway.app.state.redis_ready = True
        assert client.post("/v1/productions", json={"title": "x"}).status_code == 201
        assert client.post("/v1/productions", json={"title": "x"}).status_code == 429


def test_errors_keep_their_details_and_a_slow_step_is_not_an_outage(monkeypatch) -> None:
    refused = {"message": "the brief can't lock yet", "brief_issues": ["add a logline"]}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/script"):
            raise httpx.ReadTimeout("slow")
        if request.url.path.endswith("/producer"):
            raise httpx.ConnectError("refused")
        return httpx.Response(409, json={"detail": refused})

    monkeypatch.setattr(gateway_proxy, "require_internal_service_api_key", lambda: "internal")
    monkeypatch.setattr(
        gateway_proxy,
        "create_internal_client",
        lambda timeout, **_: httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(gateway_auth, "require_mutation_access", lambda **_kwargs: None)
    client = TestClient(gateway.app)
    locked = client.post("/v1/productions/p1/lock-brief", json={"cost_cap_usd": 5})
    assert locked.status_code == 409 and locked.json()["detail"] == refused
    slow = client.post("/v1/productions/p1/script", json={})
    assert slow.status_code == 504 and "still working" in slow.json()["detail"]
    down = client.post("/v1/productions/p1/producer", json={"message": "hi"})
    assert down.status_code == 502


def test_half_a_surrogate_pair_is_refused_and_not_a_crash(monkeypatch) -> None:
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "INTERNAL_SERVICE_API_KEY", "internal-key")
    answer = TestClient(gateway.app, raise_server_exceptions=False).post(
        "/v1/productions",
        content='{"title": "a\\ud800"}',
        headers={"x-api-key": "internal-key", "content-type": "application/json"},
    )
    assert answer.status_code == 400
    assert "can't be saved" in answer.json()["detail"]
