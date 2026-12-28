"""Contract tests keeping the Pydantic envelope models and the canonical
``schemas/event.envelope.schema.json`` in sync.

The JSON Schema is the single source of truth (issue #189). These tests assert:

1. The ``EventEnvelope`` Pydantic model declares exactly the fields the schema
   requires — if a field is added to the schema or the model without updating
   the other, the field-set comparison fails.
2. A valid ``EventEnvelope`` built for every one of the six protocol types
   serializes to a dict that passes ``jsonschema.validate`` against the schema.
3. The shared ``validate_envelope`` helper (used by the orchestrator and
   api-gateway) rejects a payload that is missing a required field, proving the
   hand-rolled checks were genuinely replaced by the schema validator.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from jsonschema import ValidationError as JSONSchemaValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "protocol-bus-mcp"))

from protocol_bus.messages import EventEnvelope, validate_protocol_payload

from shared_runtime.protocol import (
    ProtocolValidationError,
    validate_envelope,
)

SCHEMA_PATH = ROOT / "schemas" / "event.envelope.schema.json"

# The words for "how urgent" of the two transports. The event schema takes both.
EVENT_PRIORITIES = ("NORMAL", "HIGH")
BUS_PRIORITIES = ("low", "normal", "high", "critical")

PROTOCOL_PAYLOADS: dict[str, dict[str, object]] = {
    "alpha": {
        "schema_version": "v1",
        "priority": "high",
        "target_pod": "podA",
        "directive_type": "mission_assignment",
        "directive": {"mission_id": "mission-1"},
    },
    "beta": {
        "schema_version": "v1",
        "logicnode_id": "node-1",
        "confidence_score": 0.9,
        "source_language": "python",
        "payload": {},
    },
    "delta": {
        "schema_version": "v1",
        "audit_result": "pass",
        "verification_method": "static-analysis",
        "tolerance_score": 0.95,
        "findings": {},
    },
    "sigma": {
        "schema_version": "v1",
        "knowledge_type": "pattern",
        "embedding_ref": "registry://embeddings/e-1",
        "relevance_scope": "global",
        "content": {},
    },
    "omega": {
        "schema_version": "v1",
        "feature_contract": {},
        "visual_blueprint": {},
        "user_intent": "build a dashboard",
        "attachments": [],
    },
    "rho": {
        "schema_version": "v1",
        "token_budget": 1000,
        "rate_limit_action": "throttle",
        "agent_target": "AGENT-14-PYTHON",
        "metadata": {},
    },
}


@pytest.fixture(scope="module")
def schema() -> dict[str, object]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def topics() -> set[str]:
    # The schema's "topic" field is a free string; the topic catalog is enforced
    # separately. Use the protocol-derived topic so validate_envelope passes.
    return {f"protocol.{name}.event" for name in PROTOCOL_PAYLOADS}


def _envelope_for(protocol: str) -> EventEnvelope:
    return EventEnvelope.model_validate(
        {
            "event_id": f"evt-{protocol}",
            "topic": f"protocol.{protocol}.event",
            "timestamp": "2026-03-01T00:00:00+00:00",
            "producer": "protocol-bus-mcp",
            "correlation_id": f"corr-{protocol}",
            "payload_ref": f"registry://protocol/{protocol}/payload",
            "schema": f"protocol.{protocol}.v1",
            "priority": "NORMAL",
        }
    )


def test_event_envelope_model_matches_schema_required_fields(schema) -> None:
    schema_required = set(schema["required"])
    # model_fields keys use the alias ("schema") via the populate_by alias config.
    model_fields = {info.alias or name for name, info in EventEnvelope.model_fields.items()}
    assert schema_required <= model_fields, (
        f"EventEnvelope is missing required schema fields: {schema_required - model_fields}"
    )
    schema_properties = set(schema["properties"])
    assert model_fields == schema_properties, (
        "EventEnvelope fields and schema properties have drifted: "
        f"model-only={model_fields - schema_properties}, "
        f"schema-only={schema_properties - model_fields}"
    )


@pytest.mark.parametrize("protocol", sorted(PROTOCOL_PAYLOADS))
def test_pydantic_envelope_validates_against_json_schema(protocol, schema) -> None:
    # The per-protocol payload model must accept the fixture payload.
    validate_protocol_payload(protocol, PROTOCOL_PAYLOADS[protocol])

    envelope = _envelope_for(protocol)
    as_dict = envelope.model_dump(mode="json", by_alias=True)

    # Authoritative check: serialized Pydantic output passes the JSON Schema.
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        as_dict
    )


@pytest.mark.parametrize("protocol", sorted(PROTOCOL_PAYLOADS))
def test_shared_validate_envelope_accepts_model_output(protocol, schema, topics) -> None:
    envelope = _envelope_for(protocol).model_dump(mode="json", by_alias=True)
    validate_envelope(
        envelope,
        schema=schema,
        topics=topics,
    )


def test_shared_validate_envelope_rejects_missing_required_field(schema, topics) -> None:
    envelope = _envelope_for("alpha").model_dump(mode="json", by_alias=True)
    del envelope["correlation_id"]
    with pytest.raises(ProtocolValidationError):
        validate_envelope(
            envelope,
            schema=schema,
            topics=topics,
        )


def test_json_schema_rejects_bad_payload_ref(schema) -> None:
    envelope = _envelope_for("beta").model_dump(mode="json", by_alias=True)
    envelope["payload_ref"] = "http://not-a-registry-ref"
    with pytest.raises(JSONSchemaValidationError):
        Draft202012Validator(schema).validate(envelope)


# ---------------------------------------------------------------------------
# UPG-22 — priority vocabulary reconciliation.
#
# Two envelope transports disagreed on the priority vocabulary: the event
# envelope accepted NORMAL|HIGH, the bus /send body accepts
# low|normal|high|critical. The reconciliation is additive — the event schema
# now accepts both — so these tests assert both directions and, critically,
# that nothing previously valid became invalid.
# ---------------------------------------------------------------------------


def test_event_schema_still_accepts_legacy_priorities(schema) -> None:
    """Backward compatibility: the pre-UPG-22 vocabulary must stay valid."""
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    for legacy in EVENT_PRIORITIES:
        envelope = _envelope_for("alpha").model_dump(mode="json", by_alias=True)
        envelope["priority"] = legacy
        validator.validate(envelope)


@pytest.mark.parametrize("bus_priority", BUS_PRIORITIES)
def test_bus_priority_is_representable_on_event_transport(bus_priority, schema) -> None:
    """A priority valid on the bus must be representable on the event envelope."""
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    envelope = _envelope_for("alpha").model_dump(mode="json", by_alias=True)
    envelope["priority"] = bus_priority
    validator.validate(envelope)


def test_pydantic_envelope_model_accepts_every_schema_priority(schema) -> None:
    """The Pydantic Literal and the JSON Schema enum must not drift apart."""
    schema_enum = set(schema["properties"]["priority"]["enum"])
    for value in schema_enum:
        envelope = EventEnvelope.model_validate(
            {
                "event_id": "evt-priority",
                "topic": "protocol.alpha.event",
                "timestamp": "2026-03-01T00:00:00+00:00",
                "producer": "protocol-bus-mcp",
                "correlation_id": "corr-priority",
                "payload_ref": "registry://protocol/alpha/payload",
                "schema": "protocol.alpha.v1",
                "priority": value,
            }
        )
        assert envelope.priority == value
    assert schema_enum == set(EVENT_PRIORITIES) | set(BUS_PRIORITIES)
