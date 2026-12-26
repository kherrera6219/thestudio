"""messages.py: what a message on each lane has to look like."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def parse_datetime(value: str) -> datetime:
    if value.endswith("Z"):
        value = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include timezone")
    return parsed


class AlphaPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = Field(min_length=1, max_length=32)
    priority: Literal["low", "normal", "high", "critical"]
    target_pod: str = Field(min_length=1, max_length=64)
    directive_type: str = Field(min_length=1, max_length=120)
    directive: dict[str, Any] = Field(default_factory=dict)
    global_style_directives: list[str] = Field(default_factory=list)
    risk_assessment: dict[str, Any] | None = None


class BetaPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = Field(min_length=1, max_length=32)
    logicnode_id: str = Field(min_length=1, max_length=120)
    confidence_score: float = Field(ge=0.0, le=1.0)
    source_language: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class DeltaPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = Field(min_length=1, max_length=32)
    audit_result: Literal["pass", "fail", "warning"]
    verification_method: str = Field(min_length=1, max_length=120)
    tolerance_score: float = Field(ge=0.0, le=1.0)
    findings: dict[str, Any] = Field(default_factory=dict)


class SigmaPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = Field(min_length=1, max_length=32)
    knowledge_type: str = Field(min_length=1, max_length=120)
    # reserved for future semantic routing — not computed, stored, or matched today
    embedding_ref: str = Field(min_length=1, max_length=255)
    relevance_scope: str = Field(min_length=1, max_length=120)
    content: dict[str, Any] = Field(default_factory=dict)


class OmegaPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = Field(min_length=1, max_length=32)
    feature_contract: dict[str, Any] = Field(default_factory=dict)
    visual_blueprint: dict[str, Any] = Field(default_factory=dict)
    user_intent: str = Field(min_length=1, max_length=2000)
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    global_style_directives: list[str] = Field(default_factory=list)


class RhoPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = Field(min_length=1, max_length=32)
    token_budget: int = Field(ge=0)
    rate_limit_action: str = Field(min_length=1, max_length=120)
    agent_target: str = Field(min_length=1, max_length=120)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EventEnvelope(BaseModel):
    """Canonical event envelope — the single source of truth for the published
    envelope shape, mirroring ``schemas/event.envelope.schema.json``.

    The orchestrator and api-gateway validate dict payloads against that JSON
    Schema via ``jsonschema``; this Pydantic model is the typed counterpart so
    the MCP layer shares the same contract. The ``tests/services/
    test_envelope_schema_contract.py`` contract test asserts the two
    representations stay in sync across all six protocol types.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    event_id: str = Field(min_length=1)
    topic: str = Field(min_length=1)
    timestamp: str
    producer: str
    correlation_id: str
    payload_ref: str = Field(pattern=r"^registry://")
    schema_: str = Field(alias="schema")
    # Kept in sync with schemas/event.envelope.schema.json. NORMAL/HIGH are the
    # canonical values this transport writes; the lowercase bus vocabulary is
    # accepted additively so a bus-priority envelope is not rejected (UPG-22).
    priority: Literal["NORMAL", "HIGH", "low", "normal", "high", "critical"]
    traceparent: str | None = None
    tracestate: str | None = None

    @model_validator(mode="after")
    def _validate_timestamp(self) -> EventEnvelope:
        parse_datetime(self.timestamp)
        return self


class MessageEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    message_id: str
    schema_version: str = Field(min_length=1, max_length=32)
    protocol: Literal["alpha", "beta", "delta", "sigma", "omega", "rho"]
    sender: str = Field(min_length=1, max_length=120)
    recipient: str | list[str]
    correlation_id: str
    priority: Literal["low", "normal", "high", "critical"]
    timestamp: str
    payload: dict[str, Any]
    traceparent: str | None = None
    tracestate: str | None = None

    @model_validator(mode="after")
    def _validate_timestamp(self) -> MessageEnvelope:
        parse_datetime(self.timestamp)
        return self


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: str = Field(default="v1", min_length=1, max_length=32)
    protocol: Literal["alpha", "beta", "delta", "sigma", "omega", "rho"]
    sender: str = Field(min_length=1, max_length=120)
    recipient: str | list[str]
    correlation_id: str | None = Field(default=None, max_length=120)
    priority: Literal["low", "normal", "high", "critical"] = "normal"
    payload: dict[str, Any] = Field(default_factory=dict)
    traceparent: str | None = None
    tracestate: str | None = None


def validate_protocol_payload(protocol: str, payload: dict[str, Any]) -> dict[str, Any]:
    validator_map: dict[str, type[BaseModel]] = {
        "alpha": AlphaPayload,
        "beta": BetaPayload,
        "delta": DeltaPayload,
        "sigma": SigmaPayload,
        "omega": OmegaPayload,
        "rho": RhoPayload,
    }
    validator = validator_map.get(protocol)
    if validator is None:
        raise ValueError(f"unsupported protocol: {protocol}")
    validated = validator.model_validate(payload)
    return validated.model_dump(mode="json")
