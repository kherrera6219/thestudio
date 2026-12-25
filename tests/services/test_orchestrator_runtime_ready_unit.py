"""Unit tests for the orchestrator's runtime readiness and self-heal loop."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

from orchestrator import protocol as orchestrator_protocol
from orchestrator import runtime


class _FakeRedis:
    def __init__(self, ok: bool = True, fail: bool = False) -> None:
        self.ok = ok
        self.fail = fail
        self.pings = 0

    async def ping(self) -> bool:
        self.pings += 1
        if self.fail:
            raise ConnectionError("redis down")
        return self.ok


def _app(**state):
    settings = SimpleNamespace(redis_url="redis://unused:6379/0")
    return SimpleNamespace(state=SimpleNamespace(settings=settings, **state))


def test_ready_when_redis_and_schema_succeed(monkeypatch):
    calls = []
    monkeypatch.setattr(
        runtime.storage, "ensure_db_schema", lambda settings: calls.append(settings)
    )
    fake = _FakeRedis()
    app = _app(redis=fake)

    assert asyncio.run(runtime.ensure_runtime_ready(app)) == (True, True)
    assert app.state.redis_ready is True and app.state.db_ready is True
    assert len(calls) == 1

    # A second call reuses the ready state and does not ping or migrate again.
    assert asyncio.run(runtime.ensure_runtime_ready(app)) == (True, True)
    assert fake.pings == 1 and len(calls) == 1


def test_not_ready_when_redis_and_schema_fail(monkeypatch):
    def _boom(settings):
        raise RuntimeError("postgres down")

    monkeypatch.setattr(runtime.storage, "ensure_db_schema", _boom)
    app = _app(redis=_FakeRedis(fail=True))

    assert asyncio.run(runtime.ensure_runtime_ready(app)) == (False, False)
    assert app.state.redis_ready is False and app.state.db_ready is False


def test_creates_redis_client_from_settings(monkeypatch):
    fake = _FakeRedis(ok=True)
    monkeypatch.setattr(runtime.redis, "from_url", lambda url, decode_responses: fake)
    monkeypatch.setattr(runtime.storage, "ensure_db_schema", lambda settings: None)
    app = _app()

    assert asyncio.run(runtime.ensure_runtime_ready(app)) == (True, True)
    assert app.state.redis is fake


def test_self_heal_loop_retries_after_errors(monkeypatch):
    attempts = []

    async def _ready(app):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("transient")
        if len(attempts) >= 3:
            raise asyncio.CancelledError

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(runtime, "ensure_runtime_ready", _ready)
    monkeypatch.setattr(runtime.asyncio, "sleep", _no_sleep)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(runtime.runtime_self_heal_loop(_app()))
    assert len(attempts) == 3


def test_protocol_parse_date_time_reexport():
    parsed = orchestrator_protocol._parse_date_time("2026-12-20T10:00:00Z")
    assert parsed.year == 2026 and parsed.tzinfo is not None


def test_a_database_failure_is_logged_once_per_cause(monkeypatch, caplog):
    causes = ["postgres down", "postgres down", "wrong password"]

    def _boom(settings):
        raise RuntimeError(causes.pop(0))

    monkeypatch.setattr(runtime.storage, "ensure_db_schema", _boom)
    app = _app(redis=_FakeRedis())
    for _ in range(3):  # the self-heal loop comes back every few seconds
        asyncio.run(runtime.ensure_runtime_ready(app))
    logged = [str(record.exc_info[1]) for record in caplog.records if record.exc_info]
    assert logged == ["postgres down", "wrong password"]
