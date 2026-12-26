"""Jobs that start together cannot pass a spending cap (the app's real connection pool)."""

from __future__ import annotations

import importlib
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

from test_studio_generation import _locked
from test_studio_productions import client, db, pg_dsn  # noqa: F401

sp = importlib.import_module("orchestrator.storage_productions")
spend = importlib.import_module("orchestrator.storage_spend")

JOBS = 8
# The nightly run raises this: 1,250 rounds are 10,000 reservations.
ROUNDS = int(os.environ.get("STUDIO_SPEND_RACE_ROUNDS", "100"))


def _together(job) -> int:
    """Start ``JOBS`` jobs at the same moment; how many were allowed to spend."""
    barrier = threading.Barrier(JOBS)

    def run(_index: int) -> int:
        barrier.wait()
        try:
            job()
        except spend.SpendRefused:
            return 0
        return 1

    with ThreadPoolExecutor(JOBS) as pool:
        return sum(pool.map(run, range(JOBS)))


def _clear(owner: str) -> None:
    """As the database's owner: the studio itself may not remove spending."""
    with psycopg.connect(owner) as conn:
        conn.execute("DELETE FROM studio_spend_reservations")


def test_parallel_jobs_stay_under_the_monthly_cap(db, pg_dsn, monkeypatch) -> None:
    monkeypatch.setenv(spend.MONTHLY_CAP_ENV, "1")
    for _ in range(ROUNDS):
        _clear(pg_dsn)
        assert _together(lambda: spend.reserve_text(None, None, 1.0, purpose="test")) == 1


def test_parallel_jobs_stay_under_the_production_cap(client, db, pg_dsn, monkeypatch) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(client, monkeypatch)
    sp.update_production(None, pid, status="in_production")
    cap = sp.get_production(None, pid)["cost_cap_usd"]
    share = cap / 3
    for _ in range(ROUNDS):
        _clear(pg_dsn)
        assert _together(lambda: spend.reserve(None, pid, share)) == 3


def test_a_charge_that_fails_leaves_the_reservation_open(client, db, pg_dsn, monkeypatch) -> None:
    """Settling and charging are one step: neither happens without the other."""
    pid = _locked(client, monkeypatch)
    sp.update_production(None, pid, status="in_production")
    rid = spend.reserve(None, pid, 0.5)["reservation_id"]
    with psycopg.connect(pg_dsn) as conn:
        conn.execute(
            "CREATE FUNCTION refuse_charge() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'disk full'; END $$"
        )
        conn.execute(
            "CREATE TRIGGER refuse_charge BEFORE UPDATE ON productions "
            "FOR EACH ROW EXECUTE FUNCTION refuse_charge()"
        )
    try:
        with pytest.raises(Exception, match="disk full"):
            spend.settle_without_asset(None, pid, rid, 0.5, note="lost")
    finally:
        with psycopg.connect(pg_dsn) as conn:
            conn.execute("DROP FUNCTION refuse_charge() CASCADE")
    with db() as conn:
        row = conn.execute(
            "SELECT status FROM studio_spend_reservations WHERE reservation_id = %s", (rid,)
        ).fetchone()
    assert row == ("reserved",)
    assert sp.get_production(None, pid)["cost_actual_usd"] == 0.0
