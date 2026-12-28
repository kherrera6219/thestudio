"""The Health page's answer: what is wrong, since when, and what to do about it."""

from __future__ import annotations

import asyncio
import importlib
import json
import shutil
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
for part in ("services/orchestrator", "services/api-gateway", "tests/services"):
    sys.path.insert(0, str(ROOT / part))

from test_studio_productions import _make, client, db, pg_dsn  # noqa: F401

from shared_runtime import health_items, recent_errors, reference
from shared_runtime.version import VERSION

health = importlib.import_module("orchestrator.studio_health")
jobs = importlib.import_module("orchestrator.storage_jobs")
upkeep = importlib.import_module("orchestrator.storage_upkeep")
gateway_health = importlib.import_module("api_gateway.studio_health")
proxy = importlib.import_module("api_gateway.proxy")

DAY = timedelta(days=1)
SECRET_TITLE = "The film nobody may hear about"


@pytest.fixture
def sql(db, pg_dsn, monkeypatch, tmp_path):
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(tmp_path))
    health._newest_backup.cache_clear()

    def run(statement: str, *params: Any) -> None:
        with psycopg.connect(pg_dsn, autocommit=True) as conn:
            conn.execute(statement, params)

    run("DELETE FROM studio_upkeep")
    yield run
    health._newest_backup.cache_clear()


def _found(work) -> dict[str, dict[str, Any]]:
    return {one["id"]: one for one in work}


def _film(**given: Any) -> str:
    return str(_make(None, **given)["production_id"])


def _claim(pid: str | None, kind: str) -> Any:
    with reference.using("k7f3-92qd-4m8x"):
        return jobs.claim(None, pid, kind, owner="another process")


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


def test_a_failed_job_is_named_until_something_runs_again(sql) -> None:
    pid = _film(title=SECRET_TITLE)
    failed = _claim(pid, "pipeline")
    jobs.finish(None, failed, "failed", error="the prompt was: a secret")
    [one] = health._jobs(None)
    assert one["id"] == f"job:{failed.job_id}" and one["state"] == "warning"
    assert one["production_id"] == pid and one["request_id"] == "k7f3-92qd-4m8x"
    assert one["fix"] and one["since"]
    assert "secret" not in json.dumps(one) and SECRET_TITLE not in json.dumps(one)

    jobs.finish(None, _claim(pid, "pipeline"), "finished")
    [calm] = health._jobs(None)
    assert (calm["id"], calm["state"], calm["fix"]) == ("jobs", "ok", None)


def test_a_stop_an_old_failure_and_a_trashed_film_are_no_news(sql) -> None:
    stopped, old, trashed = (_film() for _ in range(3))
    jobs.finish(None, _claim(stopped, "shoot"), "stopped")
    jobs.finish(None, _claim(old, "shoot"), "failed", error="x")
    sql(
        "UPDATE studio_jobs SET finished_at = now() - INTERVAL '8 days' WHERE production_id = %s",
        old,
    )
    jobs.finish(None, _claim(trashed, "shoot"), "failed", error="x")
    sql("UPDATE productions SET deleted_at = now() WHERE production_id = %s", trashed)
    assert [one["id"] for one in health._jobs(None)] == ["jobs"]


def test_a_job_without_a_sign_of_life_is_stuck_and_a_long_one_is_shown(sql) -> None:
    stuck, long, fine = (_film() for _ in range(3))
    held = {pid: _claim(pid, "shoot") for pid in (stuck, long, fine)}
    sql(
        "UPDATE studio_jobs SET lease_until = now() - INTERVAL '5 min' WHERE production_id = %s",
        stuck,
    )
    sql(
        "UPDATE studio_jobs SET started_at = now() - INTERVAL '25 hours' WHERE production_id = %s",
        long,
    )
    found = _found(health._jobs(None))
    assert set(found) == {f"job:{held[stuck].job_id}", f"job:{held[long].job_id}"}
    assert found[f"job:{held[stuck].job_id}"]["state"] == "critical"
    assert found[f"job:{held[long].job_id}"]["state"] == "warning"


# ---------------------------------------------------------------------------
# Spending
# ---------------------------------------------------------------------------


def test_spending_near_a_cap(sql, monkeypatch) -> None:
    near, full, fine, done = (_film() for _ in range(4))
    for pid, spent in ((near, 8), (full, 10), (fine, 7.9), (done, 10)):
        sql(
            "UPDATE productions SET cost_cap_usd = 10, cost_actual_usd = %s WHERE production_id = %s",
            spent,
            pid,
        )
    sql("UPDATE productions SET status = 'delivered' WHERE production_id = %s", done)
    monkeypatch.setenv("STUDIO_MONTHLY_CAP_USD", "0")
    found = _found(health._spending(None))
    assert {name: one["state"] for name, one in found.items()} == {
        f"spend:{near}": "warning",
        f"spend:{full}": "critical",
        "spend:month": "critical",
    }
    assert "$8.00 of $10.00" in found[f"spend:{near}"]["detail"]
    assert "STUDIO_MONTHLY_CAP_USD" in found["spend:month"]["fix"]


def test_spending_that_is_fine_says_how_much(sql, monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_MONTHLY_CAP_USD", "50")
    [one] = health._spending(None)
    assert (one["id"], one["state"], one["fix"]) == ("spend", "ok", None)
    assert "of $50.00" in one["detail"]


# ---------------------------------------------------------------------------
# Backups and disk
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("days", "error", "on", "state"),
    [
        (0.5, None, True, "ok"),
        (3, None, True, "warning"),
        (8, None, True, "critical"),
        (0.5, "no room", True, "warning"),
        (None, "no room", True, "critical"),
        (None, None, True, "warning"),
        (0.5, None, False, "warning"),
    ],
)
def test_how_old_the_newest_backup_is(days, error, on, state) -> None:
    now = datetime.now(UTC)
    newest = None if days is None else (now - days * DAY).isoformat()
    one = health._backup({"error": error}, newest, now, automatic=on)
    assert one["id"] == "backup" and one["state"] == state
    assert (one["fix"] is None) == (state == "ok")
    assert "no room" not in json.dumps(one)


@pytest.mark.parametrize(
    ("days", "error", "state"),
    [
        (1, None, "ok"),
        (15, None, "warning"),
        (1, upkeep.BROKE_OFF, "warning"),
        (1, "row counts differ", "critical"),
        (None, None, "unknown"),
    ],
)
def test_how_the_last_restore_test_went(days, error, state) -> None:
    now = datetime.now(UTC)
    passed = None if days is None else (now - days * DAY).isoformat()
    one = health._restore_test({"error": error, "last_ok_at": passed}, now)
    assert one["id"] == "restore_test" and one["state"] == state


def test_the_backup_folder_is_read_again_only_when_it_changed(sql, monkeypatch) -> None:
    asked = []
    monkeypatch.setattr(health.studio_backup, "list_backups", lambda: asked.append(1) or [])
    for _ in range(3):
        assert {one["id"] for one in health._backups(None)} == {"backup", "restore_test"}
    assert not asked  # empty
    (health.studio_backup.backup_folder() / "studio-backup-20261226-120000").mkdir()
    for _ in range(3):
        health._backups(None)
    assert len(asked) == 1


@pytest.mark.parametrize(("free", "state"), [(50, "ok"), (19, "warning"), (4, "critical")])
def test_the_disk(free, state, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("STUDIO_BACKUP_DIR", str(tmp_path / "not" / "there" / "yet"))
    usage = SimpleNamespace(total=500 * 10**9, free=free * 10**9)
    asked = []
    monkeypatch.setattr(shutil, "disk_usage", lambda path: asked.append(path) or usage)
    [one] = health._disk()
    assert (one["id"], one["state"]) == ("disk", state) and f"{free}.0 GB" in one["title"]
    assert asked == [tmp_path]


# ---------------------------------------------------------------------------
# The whole answer
# ---------------------------------------------------------------------------


def _ask(client, monkeypatch, **away) -> dict[str, Any]:
    """Through the gateway, with the orchestrator of the test database behind it."""
    key = "health-test-key-0123456789abcdef0123"

    async def passed(path: str, *, params=None) -> Any:
        if away.get("orchestrator"):
            raise proxy.unreachable()
        answer = await asyncio.to_thread(client.get, path)
        assert answer.status_code == 200, answer.text
        return answer.json()

    async def ready(_app: Any) -> tuple[bool, bool]:
        return True, True

    monkeypatch.setattr("orchestrator.readiness.ensure_runtime_ready", ready)
    monkeypatch.setattr(proxy, "get_internal", passed)
    monkeypatch.setattr("api_gateway.auth.require_operator_access", lambda **_kwargs: None)
    gateway = importlib.import_module("api_gateway.main").app

    async def ask() -> httpx.Response:
        transport = httpx.ASGITransport(app=gateway)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway") as http:
            return await http.get("/v1/operations/health", headers={"x-api-key": key})

    answer = asyncio.run(ask())
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_the_whole_answer(client, sql, monkeypatch) -> None:
    recent_errors.clear()
    recent_errors.note("k7f3-92qd-4m8x")
    answer = _ask(client, monkeypatch)
    recent_errors.clear()
    assert set(answer) == {"checked_at", "items"}
    found = _found(answer["items"])
    assert {"disk", "backup", "restore_test", "jobs", "spend", "errors"} <= set(found)
    assert found["service:orchestrator"]["version"] == VERSION
    assert found["service:api-gateway"]["state"] == "ok"
    # No render worker and no message bus run here.
    assert found["service:render-worker"]["state"] == "critical"
    # The same request failed in both services, and is one error.
    assert found["errors"]["count"] == 1
    assert found["errors"]["references"] == ["k7f3-92qd-4m8x"]
    for one in answer["items"]:
        assert one["fix"] or one["state"] in {"ok", "unknown"}, one


def test_without_the_studio_service_the_gateway_still_answers(client, monkeypatch) -> None:
    found = _found(_ask(client, monkeypatch, orchestrator=True)["items"])
    assert found["service:orchestrator"]["state"] == "critical"
    assert "Start studio" in found["service:orchestrator"]["fix"]
    for name in ("disk", "backup", "restore_test", "jobs", "spend", "service:postgres"):
        assert found[name]["state"] == "unknown", name


def test_a_studio_service_that_hangs_is_away(monkeypatch) -> None:
    async def hangs(_path: str) -> Any:
        await asyncio.sleep(60)

    monkeypatch.setattr(gateway_health, "ANSWER_S", 0.05)
    monkeypatch.setattr(proxy, "get_internal", hangs)
    found = _found(asyncio.run(gateway_health.snapshot())["items"])
    assert found["service:orchestrator"]["state"] == "critical"


def test_a_check_that_hangs_costs_only_itself(client, sql, monkeypatch) -> None:
    monkeypatch.setattr(health, "ANSWER_S", 0.3)
    monkeypatch.setattr(health, "_disk", lambda: time.sleep(1))
    found = _found(_ask(client, monkeypatch)["items"])
    assert found["disk"]["state"] == "unknown" and found["backup"]["state"] == "warning"


def test_during_a_restore_nothing_waits_for_the_database(sql, monkeypatch) -> None:
    held = SimpleNamespace(job=SimpleNamespace(kind="restore"))
    keeper = SimpleNamespace(held={"job": held})
    monkeypatch.setattr(health.job_keeper, "keeper", lambda _app: keeper)
    for name in ("_backups", "_jobs", "_spending"):
        monkeypatch.setattr(health, name, lambda *_args: pytest.fail("asked the database"))

    async def none(*_args, **_kwargs):
        return []

    monkeypatch.setattr(health, "_services", none)
    app = SimpleNamespace(state=SimpleNamespace(settings=None))
    answer = asyncio.run(health.snapshot(app, redis_ready=True, db_ready=True))
    found = _found(answer["items"])
    assert found["backup"]["state"] == "unknown" and "restored" in found["backup"]["detail"]


def test_a_part_in_another_version_is_named() -> None:
    one = health_items.service("render-worker", True, version="2.4.0", expected="3.0.0")
    assert one["state"] == "warning" and "2.4.0" in one["detail"] and one["fix"]
