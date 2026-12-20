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


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(gateway, "GATEWAY_ADMIN_BYPASS", True)
    monkeypatch.setattr(gateway, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway, "_require_internal_service_api_key", lambda: "internal")
    calls: list[tuple[str, str, Any]] = []

    async def fake_get(path: str, *, params: dict[str, Any] | None = None) -> Any:
        calls.append(("GET", path, params))
        return {"path": path}

    async def fake_post(path: str, *, json_body=None, params=None, timeout=4.0) -> Any:
        calls.append(("POST", path, json_body))
        return {"status": "delivered"}

    monkeypatch.setattr(gateway, "_proxy_get_internal", fake_get)
    monkeypatch.setattr(gateway, "_proxy_post_internal", fake_post)
    with TestClient(gateway.app) as client:
        yield client, calls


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
    assert calls[-1] == ("POST", "/internal/productions/prod-1/review",
                         {"decision": "approve", "notes": "", "master_asset_id": None,
                          "reviewer": "operator"})
    assert client.post("/v1/productions/prod-1/review", json={"decision": "x"}).status_code == 422


def test_asset_content_proxy(api, monkeypatch) -> None:
    client, _ = api
    answers = {"a1": httpx.Response(200, content=b"....ftyp", headers={"content-type": "video/mp4"}),
               "a2": httpx.Response(404, json={"detail": "asset not found"}),
               "a3": httpx.Response(503, json={"detail": "down"})}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if "a4" in request.url.path:
            raise httpx.ConnectError("refused")
        return answers[request.url.path.split("/")[-2]]

    monkeypatch.setattr(gateway, "_create_internal_client",
                        lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    ok = client.get("/v1/productions/p1/assets/a1/content")
    assert ok.status_code == 200 and ok.content == b"....ftyp"
    assert ok.headers["content-type"] == "video/mp4" and seen[0].headers["x-api-key"] == "internal"
    assert client.get("/v1/productions/p1/assets/a2/content").status_code == 404
    assert client.get("/v1/productions/p1/assets/a3/content").status_code == 502
    assert client.get("/v1/productions/p1/assets/a4/content").status_code == 502
