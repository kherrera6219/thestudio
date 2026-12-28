"""One line in the gateway's log for every request, also for the ones it refuses."""

from __future__ import annotations

import importlib
import json
import logging
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api-gateway"))

from shared_runtime import body_limit, logging_config
from shared_runtime.audit_identity import key_id

gateway = importlib.import_module("api_gateway.main")
proxy = importlib.import_module("api_gateway.proxy")
rate_limit = importlib.import_module("api_gateway.rate_limit")
settings = importlib.import_module("api_gateway.settings")

ADMIN, READER, GUEST = "the-admin-key", "the-reader-key", "the-guest-key"


@pytest.fixture
def ask(monkeypatch):
    """A client of the gateway whose orchestrator answers everything with an empty object."""
    for name, value in {
        "AUTH_MODE": "api_key",
        "GATEWAY_ADMIN_BYPASS": False,
        "INTERNAL_SERVICE_API_KEY": "the-service-key",
        "ORCHESTRATOR_ADMIN_API_KEY": ADMIN,
        "ORCHESTRATOR_READONLY_API_KEY": READER,
        "ORCHESTRATOR_API_KEYS": f"{GUEST}=guest",
    }.items():
        monkeypatch.setattr(settings, name, value)

    async def answer(_path: str, **_kwargs: Any) -> Any:
        return {}

    monkeypatch.setattr(proxy, "get_internal", answer)
    monkeypatch.setattr(proxy, "post_internal", answer)
    return TestClient(gateway.app, raise_server_exceptions=False)


@pytest.fixture
def lines(monkeypatch, capsys):
    """What the gateway prints when it is set to print as little as it can."""
    audit, root = logging.getLogger(logging_config.AUDIT_LOGGER_NAME), logging.getLogger()
    kept = [(log, log.handlers[:], log.level, log.propagate) for log in (audit, root)]
    uvicorn = {name: logging.getLogger(name).level for name in ("uvicorn.access", "uvicorn")}

    def configure(log_format: str) -> Any:
        monkeypatch.setenv("LOG_LEVEL", "CRITICAL")
        monkeypatch.setenv("LOG_FORMAT", log_format)
        logging_config.configure_logging("api-gateway")
        capsys.readouterr()
        return lambda: [line for line in capsys.readouterr().out.splitlines() if "request" in line]

    yield configure
    for log, handlers, level, propagate in kept:
        log.handlers[:], log.propagate = handlers, propagate
        log.setLevel(level)
    for name, level in uvicorn.items():
        logging.getLogger(name).setLevel(level)


@pytest.mark.usefixtures("stand_in_answers")
def test_every_answer_has_one_full_line(ask, lines, monkeypatch) -> None:
    said = lines("json")
    lock = "/v1/productions/film-7/lock-brief"
    private = {"cost_cap_usd": 5, "rights_override_note": "a private note"}

    def logged(method: str, path: str, key: str | None = None, **kwargs: Any) -> dict[str, Any]:
        headers = {"x-api-key": key} if key else {}
        answer = ask.request(method, path, headers=headers, **kwargs)
        out = said()
        assert len(out) == 1, out
        for private_text in ("film-7", "a private note", "q=secret", ADMIN, READER, GUEST, "nope"):
            assert private_text not in out[0]
        entry = json.loads(out[0])
        assert entry["status"] == answer.status_code
        assert entry["method"] == method and entry["duration_ms"] >= 0 and entry["ts"]
        assert entry["request_id"] == answer.headers["x-correlation-id"]
        return entry

    template = "/v1/productions/{production_id}/lock-brief"
    done = logged("POST", lock, ADMIN, json=private)
    assert (done["status"], done["route"], done["role"]) == (200, template, "admin")
    assert (done["actor"], done["key_id"]) == ("admin key", key_id(ADMIN))
    for status, key, name, role in (
        (401, None, "unknown", ""),
        (401, "nope", "unknown", ""),
        (403, READER, "read-only key", "read"),
        (403, GUEST, "extra key", "guest"),
    ):
        entry = logged("POST", lock, key, json=private)
        assert (entry["status"], entry["route"]) == (status, template)
        assert (entry["actor"], entry["role"]) == (name, role)
        assert entry["key_id"] == (key_id(key) if role else "")
    assert logged("GET", "/v1/productions?q=secret", READER)["route"] == "/v1/productions"
    assert logged("GET", "/v1/film-7?q=secret", ADMIN)["status"] == 404
    assert logged("GET", "/v1/film-7")["route"] == "(no such route)"
    assert logged("DELETE", lock, ADMIN)["status"] == 405
    assert logged("POST", lock, ADMIN, json=[])["status"] == 422
    # Refused by the size limit, before the key is looked at.
    large = logged("POST", lock, ADMIN, content=b"x" * (body_limit.DEFAULT_MAX_REQUEST_BYTES + 1))
    assert (large["status"], large["route"], large["actor"]) == (413, template, "admin key")

    async def limited(*_args: Any, **_kwargs: Any) -> tuple[bool, int, int]:
        return True, 9, 0

    monkeypatch.setitem(gateway.app.state._state, "redis", object())
    monkeypatch.setitem(gateway.app.state._state, "redis_ready", True)
    monkeypatch.setattr(rate_limit, "check_rate_limit", limited)
    blocked = logged("POST", lock, ADMIN, json=private)
    assert (blocked["status"], blocked["route"]) == (429, template)
    assert (blocked["actor"], blocked["role"]) == ("admin key", "admin")


def test_a_crash_is_logged_too(ask, lines, monkeypatch) -> None:
    async def broken(_path: str, **_kwargs: Any) -> Any:
        raise RuntimeError("no")

    monkeypatch.setattr(proxy, "get_internal", broken)
    said = lines("json")
    assert ask.get("/v1/productions", headers={"x-api-key": ADMIN}).status_code == 500
    assert [json.loads(line)["status"] for line in said()] == [500]


@pytest.mark.usefixtures("stand_in_answers")
def test_the_plain_format_says_the_same(ask, lines) -> None:
    said = lines("plain")
    ask.get("/v1/productions?q=secret", headers={"x-api-key": READER, "x-request-id": "r-1"})
    (line,) = said()
    for part in (
        " AUDIT request request_id=r-1 method=GET route=/v1/productions status=200 duration_ms=",
        f'actor="read-only key" key_id={key_id(READER)} role=read client=',
    ):
        assert part in line
    # Nobody can add a line of their own.
    ask.get("/v1/productions", headers={"x-request-id": "r-2 status=200"})
    (line,) = said()
    assert "r-2" not in line and "status=401" in line


def test_an_address_is_kept_as_a_keyed_hash(ask, lines, monkeypatch) -> None:
    said = lines("json")

    def client() -> str:
        ask.get("/health")
        return str(json.loads(said()[0])["client"])

    first = client()
    assert first == client() and len(first) == 16 and "testclient" not in first
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_API_KEY", "another")
    monkeypatch.setattr(settings, "RATE_LIMIT_HMAC_KEY", b"another")
    assert client() != first
