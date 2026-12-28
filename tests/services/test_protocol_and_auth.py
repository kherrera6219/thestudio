import asyncio
import importlib
import json
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api-gateway"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

orchestrator_auth = importlib.import_module("orchestrator.auth")
orchestrator_protocol = importlib.import_module("orchestrator.protocol")
orchestrator_settings = importlib.import_module("orchestrator.settings")

require_roles = orchestrator_auth.require_roles
EnvelopeValidator = orchestrator_protocol.EnvelopeValidator
OrchestratorProtocolError = orchestrator_protocol.ProtocolValidationError
Settings = orchestrator_settings.Settings


def _repo_root() -> Path:
    return ROOT


def _make_settings() -> Settings:
    root = _repo_root()
    return Settings(
        redis_url="redis://redis:6379/0",
        postgres_url="postgresql://postgres:postgres@postgres:5432/ulr",
        state_stream="missions.state",
        max_stream_len=1000,
        event_schema_path=root / "schemas" / "event.envelope.schema.json",
        topics_path=root / "protocol" / "topics.yaml",
        admin_api_key="admin-key",
        internal_service_api_key="worker-key",
        readonly_api_key="viewer-key",
        extra_api_keys="operator-key=mutate,read",
    )


def _with_settings_overrides(**overrides) -> Settings:
    base = _make_settings()
    return Settings(**{**base.__dict__, **overrides})


def test_orchestrator_envelope_validator_rejects_unknown_topic() -> None:
    validator = EnvelopeValidator.load(_make_settings())
    envelope = {
        "event_id": "evt-1",
        "topic": "not.in.catalog",
        "timestamp": "2026-02-28T00:00:00+00:00",
        "producer": "test",
        "correlation_id": "agent-1",
        "payload_ref": "registry://agents/agent-1",
        "schema": "test.v1",
        "priority": "NORMAL",
    }
    with pytest.raises(OrchestratorProtocolError):
        validator.validate(envelope)


def test_auth_dependency_allows_mutate_role() -> None:
    settings = _make_settings()
    dependency = require_roles(settings, {"mutate"})
    context = asyncio.run(dependency(x_api_key="operator-key"))
    assert "mutate" in context.roles


def test_settings_api_key_roles_include_agent_service_keys(monkeypatch) -> None:
    monkeypatch.setenv("STUDIO_16_SHOT_PHOTOREAL_SERVICE_API_KEY", "python-agent-key")
    settings = _make_settings()
    assert settings.api_key_roles["python-agent-key"] == {"worker", "mutate", "internal", "read"}


def test_auth_dependency_blocks_readonly_for_mutate() -> None:
    settings = _make_settings()
    dependency = require_roles(settings, {"mutate"})
    with pytest.raises(HTTPException):
        asyncio.run(dependency(x_api_key="viewer-key"))


def test_orchestrator_envelope_load_missing_files(tmp_path: Path) -> None:
    missing_schema = _with_settings_overrides(event_schema_path=tmp_path / "missing-schema.json")
    with pytest.raises(OrchestratorProtocolError):
        EnvelopeValidator.load(missing_schema)

    missing_topics = _with_settings_overrides(topics_path=tmp_path / "missing-topics.yaml")
    with pytest.raises(OrchestratorProtocolError):
        EnvelopeValidator.load(missing_topics)


def test_orchestrator_envelope_load_rejects_empty_topics(tmp_path: Path) -> None:
    schema_path = tmp_path / "schema.json"
    topics_path = tmp_path / "topics.yaml"
    schema_path.write_text(
        json.dumps(
            {
                "required": ["event_id", "topic", "timestamp", "producer", "correlation_id"],
                "properties": {
                    "event_id": {"type": "string"},
                    "topic": {"type": "string"},
                    "timestamp": {"type": "string"},
                    "producer": {"type": "string"},
                    "correlation_id": {"type": "string"},
                    "payload_ref": {"type": "string"},
                    "schema": {"type": "string"},
                    "priority": {"type": "string", "enum": ["NORMAL", "HIGH"]},
                },
                "additionalProperties": False,
            }
        ),
        encoding="utf-8",
    )
    topics_path.write_text("topics:\n  none: true\n", encoding="utf-8")

    with pytest.raises(OrchestratorProtocolError):
        EnvelopeValidator.load(
            _with_settings_overrides(event_schema_path=schema_path, topics_path=topics_path)
        )


def test_orchestrator_envelope_validator_failure_branches() -> None:
    validator = EnvelopeValidator.load(_make_settings())
    envelope = {
        "event_id": "evt-1",
        "topic": "agent.state.changed",
        "timestamp": "2026-03-01T00:00:00+00:00",
        "producer": "orchestrator",
        "correlation_id": "agent-1",
        "payload_ref": "registry://agents/agent-1/state",
        "schema": "agent.state.v1",
        "priority": "NORMAL",
    }

    missing_required = dict(envelope)
    del missing_required["producer"]
    with pytest.raises(OrchestratorProtocolError):
        validator.validate(missing_required)

    unexpected = dict(envelope)
    unexpected["extra_field"] = "boom"
    with pytest.raises(OrchestratorProtocolError):
        validator.validate(unexpected)

    bad_payload_ref = dict(envelope)
    bad_payload_ref["payload_ref"] = "http://bad"
    with pytest.raises(OrchestratorProtocolError):
        validator.validate(bad_payload_ref)

    bad_priority = dict(envelope)
    bad_priority["priority"] = "LOW"
    with pytest.raises(OrchestratorProtocolError):
        validator.validate(bad_priority)

    bad_timestamp = dict(envelope)
    bad_timestamp["timestamp"] = "2026-03-01T00:00:00"
    with pytest.raises(OrchestratorProtocolError):
        validator.validate(bad_timestamp)


def test_orchestrator_envelope_validator_allows_unknown_when_schema_allows(tmp_path: Path) -> None:
    schema_path = tmp_path / "schema.json"
    topics_path = tmp_path / "topics.yaml"
    schema_path.write_text(
        json.dumps(
            {
                "required": [
                    "event_id",
                    "topic",
                    "timestamp",
                    "producer",
                    "correlation_id",
                    "payload_ref",
                    "schema",
                    "priority",
                ],
                "properties": {
                    "event_id": {"type": "string"},
                    "topic": {"type": "string"},
                    "timestamp": {"type": "string"},
                    "producer": {"type": "string"},
                    "correlation_id": {"type": "string"},
                    "payload_ref": {"type": "string"},
                    "schema": {"type": "string"},
                    "priority": {"type": "string", "enum": ["NORMAL", "HIGH"]},
                },
                "additionalProperties": True,
            }
        ),
        encoding="utf-8",
    )
    topics_path.write_text("- agent.state.changed\n", encoding="utf-8")
    validator = EnvelopeValidator.load(
        _with_settings_overrides(event_schema_path=schema_path, topics_path=topics_path)
    )
    envelope = {
        "event_id": "evt-1",
        "topic": "agent.state.changed",
        "timestamp": "2026-03-01T00:00:00+00:00",
        "producer": "orchestrator",
        "correlation_id": "agent-1",
        "payload_ref": "registry://agents/agent-1/state",
        "schema": "agent.state.v1",
        "priority": "NORMAL",
        "extra_field": "allowed",
    }
    validator.validate(envelope)


def test_orchestrator_envelope_validator_rejects_non_string_field() -> None:
    validator = EnvelopeValidator.load(_make_settings())
    envelope = {
        "event_id": 123,
        "topic": "agent.state.changed",
        "timestamp": "2026-03-01T00:00:00+00:00",
        "producer": "orchestrator",
        "correlation_id": "agent-1",
        "payload_ref": "registry://agents/agent-1/state",
        "schema": "agent.state.v1",
        "priority": "NORMAL",
    }
    with pytest.raises(OrchestratorProtocolError):
        validator.validate(envelope)


def test_settings_give_each_key_its_roles() -> None:
    settings = _with_settings_overrides(
        admin_api_key="",
        internal_service_api_key="",
        readonly_api_key="",
        extra_api_keys="invalid;operator-key=mutate,read;blank-key=;",
    )
    assert settings.api_key_roles == {"operator-key": {"mutate", "read"}}
