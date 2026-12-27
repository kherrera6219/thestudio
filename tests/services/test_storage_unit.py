import importlib
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

storage = importlib.import_module("orchestrator.storage")
orchestrator_models = importlib.import_module("orchestrator.models")
orchestrator_settings = importlib.import_module("orchestrator.settings")
storage_agents = importlib.import_module("orchestrator.storage_agents")
storage_core = importlib.import_module("orchestrator.storage_core")
storage_object_store = importlib.import_module("orchestrator.object_store")

Settings = orchestrator_settings.Settings


def _settings() -> Settings:
    root = ROOT
    return Settings(
        redis_url="redis://redis:6379/0",
        postgres_url="postgresql://postgres:postgres@postgres:5432/ulr",
        intake_stream="missions.intake",
        state_stream="missions.state",
        max_stream_len=1000,
        consumer_group="orchestrator",
        consumer_name="orchestrator-test",
        auto_transition_enabled=True,
        transition_step_seconds=1.0,
        intake_topic="intake.feature_contract.created",
        default_priority="NORMAL",
        producer_name="orchestrator",
        event_schema_path=root / "schemas" / "event.envelope.schema.json",
        topics_path=root / "protocol" / "topics.yaml",
        admin_api_key="admin-key",
        internal_service_api_key="worker-key",
        readonly_api_key="viewer-key",
        extra_api_keys="operator-key=mutate,read",
    )


class FakeCursor:
    def __init__(
        self,
        *,
        fetchone_results: list[Any] | None = None,
        fetchall_results: list[Any] | None = None,
    ) -> None:
        self.fetchone_results = list(fetchone_results or [])
        self.fetchall_results = list(fetchall_results or [])
        self.executed: list[tuple[str, Any]] = []
        self.transaction_calls = 0

    def execute(self, query: str, params: Any = None) -> None:
        self.executed.append((query, params))

    def fetchone(self) -> Any:
        if self.fetchone_results:
            return self.fetchone_results.pop(0)
        return None

    def fetchall(self) -> Any:
        if self.fetchall_results:
            return self.fetchall_results.pop(0)
        return []

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class _FakeTxn:
    def __enter__(self) -> _FakeTxn:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class FakeConn:
    def __init__(self, cursor: FakeCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> FakeCursor:
        return self._cursor

    def transaction(self) -> _FakeTxn:
        self._cursor.transaction_calls += 1
        return _FakeTxn()

    def __enter__(self) -> FakeConn:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        return False


class FakeTxnConn(FakeConn):
    def __init__(self, cursor: FakeCursor) -> None:
        super().__init__(cursor)
        self.closed = False

    def close(self) -> None:
        self.closed = True


def _patch_db(monkeypatch, cursors: list[FakeCursor]) -> list[FakeCursor]:
    queue = list(cursors)
    used: list[FakeCursor] = []

    def _next_conn() -> FakeConn:
        cursor = queue.pop(0)
        used.append(cursor)
        return FakeConn(cursor)

    def _db_connect(_: Settings) -> FakeConn:
        return _next_conn()

    @contextmanager
    def _get_connection():
        yield _next_conn()

    # db_connect is still used by ensure_db_schema/migrations; get_connection
    # backs all storage operations now that they borrow from the pool.
    monkeypatch.setattr(storage_core, "db_connect", _db_connect)
    monkeypatch.setattr(storage, "db_connect", _db_connect)
    for module in (
        storage,
        storage_core,
        storage_agents,
    ):
        monkeypatch.setattr(module, "get_connection", _get_connection)
    return used


def test_db_connect_raises_when_psycopg_missing(monkeypatch) -> None:
    monkeypatch.setattr(storage_core, "psycopg", None)
    with pytest.raises(RuntimeError):
        storage.db_connect(_settings())


def test_ensure_db_schema_executes_queries(monkeypatch) -> None:
    cursor = FakeCursor()
    used = _patch_db(monkeypatch, [cursor])
    storage.ensure_db_schema(_settings())
    assert used
    assert len(cursor.executed) >= 3
    # Migrations are bracketed by a session-level advisory lock/unlock.
    assert "pg_advisory_lock" in cursor.executed[0][0]
    assert any("schema_migrations" in query for query, _ in cursor.executed)
    assert any(
        "SELECT version, checksum FROM schema_migrations" in query for query, _ in cursor.executed
    )
    assert any("pg_advisory_unlock" in query for query, _ in cursor.executed)


def test_row_and_json_helpers() -> None:
    now = datetime(2026, 3, 1, tzinfo=UTC)
    assert storage._to_iso(now).endswith("+00:00")
    assert storage._to_iso("2026-03-01") == "2026-03-01"

    assert storage._json_to_dict('{"a":1}') == {"a": 1}
    assert storage._json_to_dict({"b": 2}) == {"b": 2}
    assert storage._json_to_dict(123) == {}


def test_prune_audit_tables_maps_results_and_passes_retention(monkeypatch) -> None:
    cursor = FakeCursor(
        fetchall_results=[
            [
                ("mission_state_events", 5),
                ("agent_runtime_events", 0),
                ("agent_action_events", 2),
                ("llm_usage_events", 7),
            ]
        ]
    )
    used = _patch_db(monkeypatch, [cursor])

    noted: list[tuple[str, Any]] = []
    monkeypatch.setattr(
        storage_agents.storage_audit,
        "append",
        lambda _cur, action, detail: noted.append((action, detail)),
    )
    results = storage.prune_audit_tables(_settings(), retention_days=30)
    kept = {"mission_state_events": 5, "agent_action_events": 2, "llm_usage_events": 7}
    assert noted == [("history_pruned", {"older_than_days": 30, "tables": kept})]

    assert results == [
        {"table_name": "mission_state_events", "rows_deleted": 5},
        {"table_name": "agent_runtime_events", "rows_deleted": 0},
        {"table_name": "agent_action_events", "rows_deleted": 2},
        {"table_name": "llm_usage_events", "rows_deleted": 7},
    ]
    query, params = used[0].executed[0]
    assert "prune_audit_tables(%s)" in query
    assert params == (30,)


def test_prune_audit_tables_defaults_to_settings_and_clamps(monkeypatch) -> None:
    cursor = FakeCursor(fetchall_results=[[]])
    used = _patch_db(monkeypatch, [cursor])

    results = storage.prune_audit_tables(_settings())

    assert results == []
    assert used[0].executed[0][1] == (90,)


def test_agent_heartbeat_and_event_views(monkeypatch) -> None:
    now = datetime(2026, 3, 1, tzinfo=UTC)
    first_upsert_row = (
        "AGENT-01-PM",
        "RUNNING",
        2,
        60,
        ["mission-1"],
        {"source": "test"},
        now,
        now,
    )
    second_upsert_row = (
        "AGENT-01-PM",
        "RUNNING",
        1,
        40,
        ["mission-1"],
        {"source": "test"},
        now,
        now,
    )
    _patch_db(
        monkeypatch,
        [
            FakeCursor(fetchone_results=[None, first_upsert_row]),
            FakeCursor(fetchone_results=[("RUNNING",), second_upsert_row]),
            FakeCursor(fetchone_results=[first_upsert_row]),
            FakeCursor(fetchall_results=[[first_upsert_row]]),
            FakeCursor(
                fetchall_results=[
                    [
                        (
                            1,
                            "AGENT-01-PM",
                            "IDLE",
                            "RUNNING",
                            "AGENT_STATE_CHANGED",
                            {"queue_depth": 2},
                            now,
                        )
                    ]
                ]
            ),
        ],
    )
    settings = _settings()

    inserted = storage.upsert_agent_heartbeat(
        settings,
        "AGENT-01-PM",
        "RUNNING",
        2,
        60,
        ["mission-1"],
        {"source": "test"},
        now.isoformat(),
    )
    assert inserted["state_changed"] is True
    assert inserted["state"] == "RUNNING"

    updated = storage.upsert_agent_heartbeat(
        settings,
        "AGENT-01-PM",
        "RUNNING",
        1,
        40,
        ["mission-1"],
        {"source": "test"},
        now.isoformat(),
    )
    assert updated["state_changed"] is False

    heartbeat = storage.get_agent_heartbeat(settings, "AGENT-01-PM")
    assert heartbeat is not None
    assert heartbeat["agent_id"] == "AGENT-01-PM"

    listed = storage.list_agent_heartbeats(settings, 5)
    assert listed[0]["queue_depth"] == 2

    events = storage.list_recent_agent_events(settings, 5)
    assert events[0]["event_type"] == "AGENT_STATE_CHANGED"


def test_agent_action_event_digest_insert_create_and_views(monkeypatch) -> None:
    now = datetime(2026, 3, 1, tzinfo=UTC)
    event_row = (
        "aevt-1",
        "project-1",
        "mission-1",
        "AGENT-14-PYTHON",
        "orchestrator",
        "TOOL_CALL",
        "SUCCESS",
        "artifact",
        "artifact-1",
        "pytest",
        "trace-1",
        "span-1",
        "corr-1",
        None,
        now,
        now,
        0,
        {"files": 1},
        "content-digest",
        "s3://bucket/object",
        "prev-digest",
        "event-digest",
        now,
    )
    created_row = (
        "aevt-created",
        "project-1",
        "mission-1",
        "AGENT-14-PYTHON",
        "orchestrator",
        "BUILD",
        "SUCCESS",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        now,
        now,
        0,
        {},
        None,
        None,
        None,
        "created-digest",
        now,
    )
    _patch_db(
        monkeypatch,
        [
            FakeCursor(fetchone_results=[("prev-digest",), event_row]),
            FakeCursor(fetchone_results=[None, created_row]),
            FakeCursor(fetchall_results=[[event_row]]),
            FakeCursor(fetchall_results=[[event_row]]),
        ],
    )
    settings = _settings()
    record = orchestrator_models.AgentActionEventRecord(
        event_id="aevt-1",
        project_id="project-1",
        mission_id="mission-1",
        agent_id="AGENT-14-PYTHON",
        service_name="orchestrator",
        event_type="TOOL_CALL",
        status="SUCCESS",
        object_type="artifact",
        object_id="artifact-1",
        tool_name="pytest",
        trace_id="trace-1",
        span_id="span-1",
        correlation_id="corr-1",
        parent_event_id=None,
        started_at=now,
        ended_at=now,
        duration_ms=None,
        payload_summary={"files": 1},
        content_sha256="content-digest",
        blob_ref="s3://bucket/object",
        prev_event_digest_sha256=None,
        event_digest_sha256="pending",
        created_at=now,
    )

    inserted = storage.insert_agent_action_event(settings, record)
    assert inserted["event_id"] == "aevt-1"
    assert inserted["prev_event_digest_sha256"] == "prev-digest"
    assert inserted["duration_ms"] == 0

    created = storage.create_agent_action_event(
        settings,
        project_id="project-1",
        mission_id="mission-1",
        agent_id="AGENT-14-PYTHON",
        service_name="orchestrator",
        event_type="BUILD",
        started_at=now,
        ended_at=now,
        payload_summary=None,
    )
    assert created["event_id"] == "aevt-created"
    assert created["payload_summary"] == {}

    assert storage_agents._normalize_payload_summary(["not", "a", "dict"]) == {}
    assert storage_agents._event_duration_ms("bad", now) is None
    assert storage_agents._content_digest(
        record.model_copy(
            update={"content_sha256": None, "payload_summary": {}, "blob_ref": "blob"}
        )
    )


def test_insert_agent_action_event_acquires_advisory_lock_before_reading_prev_digest(
    monkeypatch,
) -> None:
    """Regression: without a lock, two concurrent writers for the same
    project_id could both read the same prev_digest and both chain a new
    event onto it, forking the tamper-evident hash chain with no error.
    The read-then-chain critical section must be serialized per project_id.
    """
    now = datetime(2026, 3, 1, tzinfo=UTC)
    event_row = (
        "aevt-1",
        "project-1",
        "mission-1",
        "AGENT-14-PYTHON",
        "orchestrator",
        "TOOL_CALL",
        "SUCCESS",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        now,
        now,
        0,
        {},
        None,
        None,
        "prev-digest",
        "event-digest",
        now,
    )
    cursor = FakeCursor(fetchone_results=[("prev-digest",), event_row])
    _patch_db(monkeypatch, [cursor])
    settings = _settings()
    record = orchestrator_models.AgentActionEventRecord(
        event_id="aevt-1",
        project_id="project-1",
        mission_id="mission-1",
        agent_id="AGENT-14-PYTHON",
        service_name="orchestrator",
        event_type="TOOL_CALL",
        status="SUCCESS",
        started_at=now,
        ended_at=now,
        payload_summary={},
        event_digest_sha256="pending",
        created_at=now,
    )

    storage.insert_agent_action_event(settings, record)

    queries = [entry[0] for entry in cursor.executed]
    lock_index = next(i for i, q in enumerate(queries) if "pg_advisory_xact_lock" in q)
    select_index = next(i for i, q in enumerate(queries) if "SELECT event_digest_sha256" in q)
    insert_index = next(i for i, q in enumerate(queries) if "INSERT INTO agent_action_events" in q)
    assert lock_index < select_index < insert_index
    lock_params = cursor.executed[lock_index][1]
    assert lock_params == ("project-1",)
