"""Sends traces when there is something to send them to, and is quiet when there is not.

Jaeger is optional: most PCs run without it. The normal exporter would then try each batch
again and again, and fill the log with errors. This one looks whether the address answers, drops
the batch when it does not, and looks again a minute later, so that Jaeger may be started, and
stopped, at any time.
"""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlsplit

from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

LOGGER = logging.getLogger(__name__)
LOOK_AGAIN_SECONDS = 60.0
_ANSWER_SECONDS = 0.5


def answers(endpoint: str) -> bool | None:
    """Whether something listens there. None when no such computer is known: not installed."""
    where = urlsplit(endpoint)
    port = where.port or (443 if where.scheme == "https" else 80)
    try:
        with socket.create_connection((where.hostname or "", port), timeout=_ANSWER_SECONDS):
            return True
    except socket.gaierror:
        return None
    except OSError:
        return False


class QuietExporter(SpanExporter):
    """An OTLP exporter for a collector that may not be there."""

    def __init__(
        self,
        endpoint: str,
        *,
        sends: SpanExporter | None = None,
        there: Callable[[str], bool | None] = answers,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._endpoint = endpoint
        self._sends = sends or OTLPSpanExporter(endpoint=endpoint)
        self._there = there
        self._clock = clock
        self._away_until = float("-inf")
        self._was_there: bool | None = None

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Send the batch, or drop it when nobody is there to take it."""
        if self._clock() < self._away_until:
            return SpanExportResult.SUCCESS
        there = self._there(self._endpoint) is True
        if there != self._was_there:
            self._was_there = there
            LOGGER.info("traces are %s", "sent" if there else "not kept: no Jaeger is running")
        if not there:
            self._away_until = self._clock() + LOOK_AGAIN_SECONDS
            return SpanExportResult.SUCCESS
        return self._sends.export(spans)

    def shutdown(self) -> None:
        """Close the connection to the collector."""
        self._sends.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        """Nothing is kept here, so there is nothing to wait for."""
        return self._sends.force_flush(timeout_millis)


__all__: list[Any] = ["LOOK_AGAIN_SECONDS", "QuietExporter", "answers"]
