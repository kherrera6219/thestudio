"""own_calls.py: calls to the studio's own services, traced and with the reference number.

httpx is not instrumented in the orchestrator, on purpose: that would put trace headers on
every call, also on those to AI providers, who then could tell which calls belong together.
So the header and the span are added here, by name, and nowhere else.
``tests/security/test_outgoing_headers.py`` compares what every provider client sends.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from shared_runtime import reference
from shared_runtime.trace_context import inject_w3c_trace_context

from .tracing import _enabled


@contextmanager
def calling(
    service: str, what: str, headers: dict[str, str] | None = None
) -> Iterator[dict[str, Any]]:
    """One call, or several that belong together, to a service of ours. Gives its headers."""
    if not _enabled():
        yield reference.headers(headers)
        return
    from opentelemetry import trace

    tracer = trace.get_tracer(__name__)
    with tracer.start_as_current_span(
        f"{service} {what}", kind=trace.SpanKind.CLIENT, attributes={"peer.service": service}
    ):
        yield inject_w3c_trace_context(reference.headers(headers))
