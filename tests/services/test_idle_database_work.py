"""An idle studio leaves its database alone, and a running film still shows at once.

A real orchestrator and a real PostgreSQL; the statements are counted on the wire between them.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / "services"), str(ROOT / "scripts")]

from statement_counter import StatementCounter
from test_live_job_recovery import Live, database  # noqa: F401
from test_studio_productions import pg_dsn  # noqa: F401

psycopg = pytest.importorskip("psycopg")

SECONDS = 15
# In 15 seconds it was 855 statements before Phase 8 (3,421 a minute) and is about 40 now. The
# goal was a fifth of 855; this stays well under that and leaves room for a slow PC.
MOST_STATEMENTS = 90
# The roles look every 5 seconds, as before; the rest is for a busy PC.
SHOWS_WITHIN = 7.0

_LINKS_WITHOUT_INDEX = """
    SELECT c.conrelid::regclass::text || '.' || a.attname
    FROM pg_constraint c
    JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
    WHERE c.contype = 'f' AND c.conrelid::regclass::text LIKE 'production%'
      AND NOT EXISTS (SELECT 1 FROM pg_index i
                      WHERE i.indrelid = c.conrelid AND i.indkey[0] = c.conkey[1])
"""


def _working(live: Live) -> list[str]:
    snapshot = live.api.get("/internal/operations/agents").json()
    return [role["agent_id"] for role in snapshot["agents"] if role["active_production_ids"]]


def test_an_idle_studio_asks_little_and_a_running_film_shows_at_once(
    database,
    tmp_path,
) -> None:
    counter = StatementCounter(database)
    live = Live(counter.dsn, tmp_path)
    try:
        # The studio's own times, not the short ones of the recovery tests.
        live.start(
            STUDIO_JOB_LEASE_SECONDS="60",
            STUDIO_JOB_HEARTBEAT_SECONDS="10",
            STUDIO_JOB_SWEEP_SECONDS="15",
        )
        live.until(lambda: "WITH beats" in " ".join(counter.statements), "no heartbeat")
        time.sleep(1)
        counter.reset()
        time.sleep(SECONDS)
        assert 0 < counter.count <= MOST_STATEMENTS, counter.statements.most_common(8)

        assert _working(live) == []
        with psycopg.connect(database, autocommit=True) as conn:
            assert conn.execute(_LINKS_WITHOUT_INDEX).fetchall() == []
            conn.execute(
                "INSERT INTO productions (production_id, project_id, title, status) "
                "VALUES ('film', 'p', 'Kite', 'in_production')"
            )
            conn.execute(
                "INSERT INTO studio_jobs (job_id, production_id, kind, status, owner, token, "
                "lease_until, roles_json) VALUES ('job', 'film', 'produce', 'running', 'other', "
                "1, clock_timestamp() + INTERVAL '1 minute', '[\"DIRECTOR\"]')"
            )
        waited = live.until(lambda: _working(live), "the running film did not show", 30)
        assert waited <= SHOWS_WITHIN
    finally:
        live.kill()
        counter.close()
