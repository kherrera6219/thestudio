"""The envelope around each event that the orchestrator writes to Redis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from shared_runtime.protocol import ProtocolValidationError, validate_envelope

from .settings import Settings

__all__ = ["EnvelopeValidator", "ProtocolValidationError"]


@dataclass
class EnvelopeValidator:
    schema: dict[str, Any]
    topics: set[str]

    @classmethod
    def load(cls, settings: Settings) -> EnvelopeValidator:
        if not settings.event_schema_path.exists():
            raise ProtocolValidationError(f"event schema not found: {settings.event_schema_path}")
        if not settings.topics_path.exists():
            raise ProtocolValidationError(f"topics file not found: {settings.topics_path}")

        schema = json.loads(settings.event_schema_path.read_text(encoding="utf-8"))

        topics: set[str] = set()
        for raw_line in settings.topics_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line.startswith("- "):
                topics.add(line[2:].strip())

        if not topics:
            raise ProtocolValidationError("no topics configured")

        return cls(schema=schema, topics=topics)

    def validate(self, envelope: dict[str, Any]) -> None:
        validate_envelope(envelope, schema=self.schema, topics=self.topics)
