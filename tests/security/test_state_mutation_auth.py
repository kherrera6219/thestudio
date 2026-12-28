import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "services" / "api-gateway"))
sys.path.append(str(ROOT / "services" / "orchestrator"))

import api_gateway.main as api_gateway_main

gateway_auth = importlib.import_module("api_gateway.auth")
gateway_proxy = importlib.import_module("api_gateway.proxy")
gateway_settings = importlib.import_module("api_gateway.settings")

api_app = api_gateway_main.app


def test_gateway_operations_require_auth_in_api_key_mode(monkeypatch) -> None:
    # C-2: operator routes had no gateway-side auth in api_key mode.
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    client = TestClient(api_app)
    for path in (
        "/v1/operations/summary",
        "/v1/operations/events",
        "/v1/productions",
        "/v1/studio/spend",
    ):
        response = client.get(path)
        assert response.status_code == 401, path


@pytest.mark.usefixtures("stand_in_answers")
def test_gateway_operations_allow_valid_read_key(monkeypatch) -> None:
    # C-2: a configured key with the read role is accepted.
    monkeypatch.setattr(gateway_settings, "AUTH_MODE", "api_key")
    monkeypatch.setattr(gateway_settings, "GATEWAY_ADMIN_BYPASS", False)
    monkeypatch.setattr(gateway_auth, "gateway_api_key_roles", lambda: {"read-key": {"read"}})

    async def _fake_internal(_path, *, params=None):
        return {"ok": True}

    monkeypatch.setattr(gateway_proxy, "get_internal", _fake_internal)
    client = TestClient(api_app)
    response = client.get(
        "/v1/operations/summary",
        headers={"X-API-Key": "read-key"},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True

    forbidden = client.get(
        "/v1/operations/summary",
        headers={"X-API-Key": "unknown-key"},
    )
    assert forbidden.status_code == 401
