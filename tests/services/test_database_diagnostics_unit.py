"""Phase 4 (COMPLETION_PLAN_2026-10-26): database diagnostics + delta gate preservation."""

from __future__ import annotations

import importlib
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

storage_core = importlib.import_module("orchestrator.storage_core")
storage = importlib.import_module("orchestrator.storage")


class _Cursor:
    """Fake cursor: pg_class estimates are stale, exact COUNT(*) answers differ."""

    exact_counts = {"productions": 42, "production_shots": 7}
    estimates = [("productions", 3), ("production_shots", -1), ("agent_action_events", 5_000_000)]

    def __init__(self) -> None:
        self.executed: list[tuple[str, Any]] = []
        self._last = ""

    def execute(self, query: str, params: Any = None) -> None:
        self.executed.append((query, params))
        self._last = query

    def fetchone(self) -> Any:
        return ("011", 11)

    def fetchall(self) -> Any:
        if "COUNT(*) FROM" in self._last:
            tables = [part.split()[0] for part in self._last.split("COUNT(*) FROM ")[1:]]
            return [(table, self.exact_counts.get(table, 0)) for table in tables]
        return list(self.estimates)

    def __enter__(self) -> _Cursor:
        return self

    def __exit__(self, *a: Any) -> bool:
        return False


class _Conn:
    def __init__(self, cur: _Cursor) -> None:
        self._cur = cur

    def cursor(self) -> _Cursor:
        return self._cur


def test_get_database_diagnostics_reports_counts(monkeypatch: Any) -> None:
    cur = _Cursor()

    @contextmanager
    def fake_conn():
        yield _Conn(cur)

    monkeypatch.setattr(storage_core, "get_connection", fake_conn)
    monkeypatch.setattr(storage_core, "_pool", None)
    settings = SimpleNamespace(db_pool_min_size=2, db_pool_max_size=10)
    result = storage.get_database_diagnostics(settings)
    assert result["latest_migration_version"] == "011"
    assert result["migration_count"] == 11
    # Stale/never-analyzed estimates are replaced by exact counts...
    assert result["table_counts"]["productions"] == 42
    assert result["table_counts"]["production_shots"] == 7
    # ...while a genuinely large table keeps its estimate (no full scan).
    assert result["table_counts"]["agent_action_events"] == 5_000_000
    assert not any("FROM agent_action_events" in q for q, _ in cur.executed if "COUNT" in q)
    # One question for all tables: the page asks every few seconds.
    assert len(cur.executed) == 3
    assert result["pool"]["initialized"] is False


def test_get_database_diagnostics_survives_db_failure(monkeypatch: Any) -> None:
    @contextmanager
    def boom():
        raise RuntimeError("db down")
        yield  # pragma: no cover

    monkeypatch.setattr(storage_core, "get_connection", boom)
    result = storage.get_database_diagnostics(SimpleNamespace())
    assert result["table_counts"]["productions"] == 0
    assert result["latest_migration_version"]


def test_v011_migration_present() -> None:
    path = (
        ROOT
        / "services"
        / "orchestrator"
        / "orchestrator"
        / "migrations"
        / "V011_database_performance_indexes.sql"
    )
    text = path.read_text(encoding="utf-8")
    for idx in (
        "idx_mission_knowledge_language",
        "idx_mission_logicnodes_domain",
        "idx_missions_project_state",
    ):
        assert idx in text
