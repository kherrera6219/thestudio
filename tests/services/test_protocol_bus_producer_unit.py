import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

from orchestrator import protocol_bus_producer


def _settings(**overrides):
    defaults = {
        "protocol_bus_url": "http://protocol-bus.test",
        "protocol_bus_api_key": "bus-key",
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def test_send_protocol_message_returns_false_when_bus_url_missing() -> None:
    assert (
        protocol_bus_producer.send_protocol_message(
            settings=_settings(protocol_bus_url=""),
            protocol="alpha",
            sender="AGENT-02-CEO",
            recipient="AGENT-12-PODA-MGR",
            payload={"directive": "build"},
        )
        is False
    )


def test_send_protocol_message_returns_false_on_http_error(monkeypatch) -> None:
    requests = []

    def _ask(method, url, **given):
        requests.append((method, url, given))
        return httpx.Response(503)

    monkeypatch.setattr(protocol_bus_producer, "_ask", _ask)

    assert (
        protocol_bus_producer.send_protocol_message(
            settings=_settings(),
            protocol="alpha",
            sender="AGENT-02-CEO",
            recipient="AGENT-12-PODA-MGR",
            payload={"directive": "build"},
            correlation_id="mission-1",
            timeout=1.5,
        )
        is False
    )

    method, url, given = requests[0]
    assert (method, url) == ("POST", "http://protocol-bus.test/send")
    assert given["timeout"] == 1.5
    assert given["headers"]["X-API-Key"] == "bus-key"
    assert given["headers"]["X-Agent-Id"] == "AGENT-02-CEO"
    assert json.loads(given["body"])["correlation_id"] == "mission-1"


def test_send_protocol_message_returns_false_on_network_exception(monkeypatch) -> None:
    def _ask(*_args, **_given):
        raise httpx.ConnectTimeout("event bus down")

    monkeypatch.setattr(protocol_bus_producer, "_ask", _ask)

    assert (
        protocol_bus_producer.send_protocol_message(
            settings=_settings(),
            protocol="omega",
            sender="AGENT-01-PM",
            recipient=["AGENT-02-CEO"],
            payload={"user_intent": "plan"},
        )
        is False
    )


def test_fetch_lane_activity_returns_none_when_bus_url_missing() -> None:
    assert (
        protocol_bus_producer.fetch_lane_activity(settings=_settings(protocol_bus_url="")) is None
    )


def test_fetch_lane_activity_returns_parsed_json_on_success(monkeypatch) -> None:
    body = json.dumps({"generated_at": "now", "redis_ready": True, "lanes": {"alpha": {}}}).encode(
        "utf-8"
    )
    requests = []

    def _ask(method, url, **given):
        requests.append((method, url, given))
        return httpx.Response(200, content=body)

    monkeypatch.setattr(protocol_bus_producer, "_ask", _ask)

    result = protocol_bus_producer.fetch_lane_activity(settings=_settings(), timeout=2.0)

    assert result == {"generated_at": "now", "redis_ready": True, "lanes": {"alpha": {}}}
    method, url, given = requests[0]
    assert url == "http://protocol-bus.test/lane-stats"
    assert method == "GET"
    assert given["timeout"] == 2.0
    assert given["headers"]["X-API-Key"] == "bus-key"


def test_fetch_lane_activity_returns_none_on_http_error(monkeypatch) -> None:
    monkeypatch.setattr(protocol_bus_producer, "_ask", lambda *_, **_given: httpx.Response(503))

    assert protocol_bus_producer.fetch_lane_activity(settings=_settings()) is None


def test_fetch_lane_activity_returns_none_on_network_exception(monkeypatch) -> None:
    def _ask(*_args, **_given):
        raise httpx.ConnectTimeout("event bus down")

    monkeypatch.setattr(protocol_bus_producer, "_ask", _ask)

    assert protocol_bus_producer.fetch_lane_activity(settings=_settings()) is None
