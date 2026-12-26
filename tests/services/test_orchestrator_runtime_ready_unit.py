"""Unit tests for the orchestrator's runtime readiness and self-heal loop."""

import asyncio
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

from orchestrator import database_probe, runtime
from orchestrator import protocol as orchestrator_protocol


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


class _FakeProbe:
    """Stands in for the database's own connection; ``answers`` holds one item per check."""

    def __init__(self, *answers: Exception | None) -> None:
        self.answers = list(answers)
        self.checks = 0
        self.closed = False

    async def check(self) -> None:
        self.checks += 1
        answer = self.answers.pop(0) if self.answers else None
        if answer is not None:
            raise answer

    def close(self) -> None:
        self.closed = True


def _app(**state):
    state.setdefault("db_probe", _FakeProbe())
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

    # A request reuses what the last check found: no ping, no question, no migration.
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

    monkeypatch.setattr(runtime, "refresh_runtime", _ready)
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


def _states(app, checks: int) -> list[tuple[bool, bool]]:
    async def run():
        return [await runtime.refresh_runtime(app) for _ in range(checks)]

    return asyncio.run(run())


def test_the_flags_follow_an_outage_and_the_schema_is_applied_once(monkeypatch, caplog):
    applied = []
    monkeypatch.setattr(runtime.storage, "ensure_db_schema", applied.append)
    away = OSError("connection refused")
    app = _app(redis=_FakeRedis(), db_probe=_FakeProbe(None, away, away, None))

    assert _states(app, 4) == [(True, True), (True, False), (True, False), (True, True)]
    assert len(applied) == 1
    assert caplog.text.count("the database is not ready") == 1  # once per cause
    assert caplog.text.count("the database answers again") == 1
    assert app.state.db_error is None


def test_redis_going_away_leaves_the_database_ready(monkeypatch):
    monkeypatch.setattr(runtime.storage, "ensure_db_schema", lambda _settings: None)
    client = _FakeRedis()
    app = _app(redis=client)
    assert _states(app, 1) == [(True, True)]
    client.fail = True
    assert _states(app, 1) == [(False, True)]
    client.fail = False
    assert _states(app, 1) == [(True, True)]


def test_a_redis_that_never_answers_counts_as_away(monkeypatch):
    class _Silent:
        async def ping(self):
            await asyncio.Event().wait()

    monkeypatch.setattr(runtime, "REDIS_ANSWER_SECONDS", 0.01)
    assert asyncio.run(runtime.redis_answers(_Silent())) is False


def test_requests_do_not_ask_while_the_loop_does(monkeypatch):
    monkeypatch.setattr(runtime.storage, "ensure_db_schema", lambda _settings: None)

    async def run():
        probe = _FakeProbe(OSError("down"))
        app = _app(redis=_FakeRedis(), db_probe=probe)
        await runtime.refresh_runtime(app)
        app.state.self_heal_task = asyncio.create_task(asyncio.sleep(60))
        answers = {await runtime.ensure_runtime_ready(app) for _ in range(50)}
        app.state.self_heal_task.cancel()
        return answers, probe.checks

    assert asyncio.run(run()) == ({(True, False)}, 1)


def test_the_loop_closes_its_connection_when_it_ends(monkeypatch):
    monkeypatch.setattr(runtime.storage, "ensure_db_schema", lambda _settings: None)

    async def run():
        probe = _FakeProbe()
        app = _app(redis=_FakeRedis(), db_probe=probe)
        task = asyncio.create_task(runtime.runtime_self_heal_loop(app))
        while not probe.checks:  # noqa: ASYNC110 - one turn of the loop, not a wait
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return probe.closed, app.state.db_probe

    assert asyncio.run(run()) == (True, None)


def test_a_hanging_question_is_never_joined_by_a_second(monkeypatch):
    release, asked = threading.Event(), []

    def _hang(_url):
        asked.append(1)
        release.wait(10)
        raise OSError("gave up")

    monkeypatch.setattr(database_probe.storage_core, "open_connection", _hang)
    monkeypatch.setattr(database_probe, "PROBE_SECONDS", 0.01)
    probe = database_probe.DatabaseProbe(SimpleNamespace(postgres_url="unused"))

    async def run():
        for _ in range(5):
            with pytest.raises(TimeoutError):
                await probe.check()

    asyncio.run(run())
    release.set()
    probe.close()
    assert len(asked) == 1
