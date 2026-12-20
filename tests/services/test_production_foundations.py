import asyncio
import importlib
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api-gateway"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

api_gateway_main = importlib.import_module("api_gateway.main")
orchestrator_main = importlib.import_module("orchestrator.main")

api_app = api_gateway_main.app
orchestrator_app = orchestrator_main.app


class FakeRedis:
    def __init__(self) -> None:
        self._kv: dict[str, str] = {}
        self.xadd_calls: list[tuple[str, dict[str, str]]] = []

    async def ping(self) -> bool:
        return True

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False) -> bool:
        if nx and key in self._kv:
            return False
        self._kv[key] = value
        return True

    async def get(self, key: str) -> str | None:
        return self._kv.get(key)

    async def delete(self, key: str) -> int:
        return 1 if self._kv.pop(key, None) is not None else 0

    async def xadd(
        self,
        stream: str,
        fields: dict[str, str],
        maxlen: int | None = None,
        approximate: bool = False,
    ) -> str:
        self.xadd_calls.append((stream, fields))
        return f"{len(self.xadd_calls)}-0"

    async def incr(self, key: str) -> int:
        current = int(self._kv.get(key, "0"))
        current += 1
        self._kv[key] = str(current)
        return current

    async def expire(self, key: str, seconds: int) -> bool:
        return True

    async def aclose(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def xread(self, **_kwargs) -> list[tuple[str, list[tuple[str, dict[str, str]]]]]:
        return []


class FakeTask:
    def __init__(self, *, done: bool = False) -> None:
        self._done = done

    def done(self) -> bool:
        return self._done

    def cancel(self) -> None:
        self._done = True

    def __await__(self):
        async def _cancelled():
            raise asyncio.CancelledError

        return _cancelled().__await__()


def _stub_gateway_create(monkeypatch) -> None:
    async def _proxy_post_internal(path: str, *, json_body: dict[str, Any]) -> dict[str, Any]:
        assert path == "/missions"
        return {
            "mission_id": json_body["mission_id"],
            "prompt": json_body["prompt"],
            "requested_target_language": json_body.get("requested_target_language"),
            "metadata": json_body.get("metadata", {}),
            "state": "QUEUED",
            "created_at": json_body["created_at"],
        }

    monkeypatch.setattr(api_gateway_main, "_proxy_post_internal", _proxy_post_internal)


def test_gateway_readyz_returns_503_on_dependency_failure(monkeypatch) -> None:
    async def _dependency_status() -> dict[str, bool]:
        return {"orchestrator_healthy": False, "redis_healthy": True}

    monkeypatch.setattr(api_gateway_main, "_dependency_status", _dependency_status)
    client = TestClient(api_app)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["detail"]["ready"] is False


def test_gateway_echoes_correlation_id_header(monkeypatch) -> None:
    async def _dependency_status() -> dict[str, bool]:
        return {"orchestrator_healthy": True, "redis_healthy": True}

    monkeypatch.setattr(api_gateway_main, "_dependency_status", _dependency_status)
    client = TestClient(api_app)
    response = client.get("/health", headers={"x-request-id": "gateway-correlation-123"})

    assert response.status_code == 200
    assert response.headers["X-Correlation-Id"] == "gateway-correlation-123"


def test_gateway_stream_state_endpoint(monkeypatch) -> None:
    class StreamRedis(FakeRedis):
        def __init__(self) -> None:
            super().__init__()
            self.read_calls = 0

        async def xread(
            self, **_kwargs
        ) -> list[tuple[str, list[tuple[str, dict[str, str]]]]]:
            self.read_calls += 1
            if self.read_calls == 1:
                return [
                    (
                        "missions.state",
                        [
                            (
                                "1-0",
                                {
                                    "event_type": "MISSION_RUNNING",
                                    "mission_id": "mission-1",
                                    "state": "RUNNING",
                                    "created_at": "2026-03-04T00:00:00+00:00",
                                    "payload": (
                                        '{"mission_id":"mission-1","event_type":"MISSION_RUNNING",'
                                        '"state":"RUNNING"}'
                                    ),
                                    "envelope": (
                                        '{"topic":"fusion.requested","producer":"orchestrator"}'
                                    ),
                                },
                            )
                        ],
                    )
                ]
            raise asyncio.CancelledError

    monkeypatch.setattr(api_gateway_main, "GATEWAY_ADMIN_BYPASS", True)
    stream_redis = StreamRedis()
    with TestClient(api_app) as client:
        api_app.state.redis = stream_redis
        api_app.state.redis_ready = True

        with client.stream(
            "GET",
            "/v1/stream/state?mission_id=mission-1&include_agent_events=false",
        ) as response:
            assert response.status_code == 200
            body = ""
            for chunk in response.iter_text():
                body += chunk
                if "MISSION_RUNNING" in body:
                    break

    assert "event: connected" in body
    assert "event: state_event" in body
    assert "MISSION_RUNNING" in body


def test_gateway_stream_state_endpoint_requires_redis(monkeypatch) -> None:
    monkeypatch.setattr(api_gateway_main, "GATEWAY_ADMIN_BYPASS", True)
    with TestClient(api_app) as client:
        api_app.state.redis = None
        api_app.state.redis_ready = False

        response = client.get("/v1/stream/state")

    assert response.status_code == 503
    assert "redis dependency is not installed" in response.json()["detail"]


def test_orchestrator_echoes_correlation_id_header(monkeypatch) -> None:
    async def _runtime_ready(_: object) -> tuple[bool, bool]:
        return True, True

    monkeypatch.setattr(orchestrator_main, "ensure_runtime_ready", _runtime_ready)
    monkeypatch.setattr(orchestrator_main.storage, "count_missions", lambda *_: 0)
    client = TestClient(orchestrator_app)
    response = client.get("/health", headers={"x-request-id": "orchestrator-correlation-123"})

    assert response.status_code == 200
    assert response.headers["X-Correlation-Id"] == "orchestrator-correlation-123"


def test_gateway_metrics_endpoint_exposes_prometheus_payload() -> None:
    client = TestClient(api_app)
    client.get("/")
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "api_gateway_http_requests_total" in response.text


def test_gateway_adds_security_headers() -> None:
    client = TestClient(api_app)
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Cache-Control"] == "no-store"


def test_orchestrator_readyz_reports_ready(monkeypatch) -> None:
    async def _runtime_ready(_: Any) -> tuple[bool, bool]:
        return True, True

    monkeypatch.setattr(orchestrator_main, "ensure_runtime_ready", _runtime_ready)
    monkeypatch.setattr(orchestrator_main.qdrant_store, "qdrant_ready", lambda *_: True)
    monkeypatch.setattr(orchestrator_main.milvus_store, "milvus_ready", lambda *_: True)
    monkeypatch.setattr(orchestrator_main.neo4j_store, "neo4j_ready", lambda *_: True)
    monkeypatch.setattr(orchestrator_main.object_store, "object_storage_ready", lambda *_: True)
    with TestClient(orchestrator_app) as client:
        orchestrator_app.state.protocol_ready = True
        response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json()["ready"] is True
