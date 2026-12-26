from __future__ import annotations

import logging
from typing import Any

from shared_runtime import config
from shared_runtime.trace_context import (
    extract_envelope_trace_context,
    extract_w3c_trace_context,
    inject_envelope_trace_context,
    inject_w3c_trace_context,
)

LOGGER = logging.getLogger(__name__)


def _enabled() -> bool:
    return config.flag("OTEL_TRACING_ENABLED")


def _sampling_ratio() -> float:
    """Head-based trace sampling ratio (0.0–1.0).

    Defaults to 0.1 (10%) to bound production trace volume and storage; set
    OTEL_SAMPLING_RATIO=1.0 in dev to capture every trace. A ParentBased
    sampler wraps this so child spans honor the parent's sampling decision.
    """
    return config.number("OTEL_SAMPLING_RATIO")


def configure_tracing(app: Any, *, service_name: str) -> bool:
    if not _enabled():
        return False

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
    except Exception as exc:
        LOGGER.warning("tracing disabled (dependencies unavailable): %s", exc)
        return False

    endpoint = config.text("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT")
    sampler = ParentBased(root=TraceIdRatioBased(_sampling_ratio()))
    resource = Resource.create({"service.name": service_name})
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider(resource=resource, sampler=sampler)
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)

    try:
        FastAPIInstrumentor.instrument_app(app, excluded_urls="/health,/readyz,/metrics")
    except Exception as exc:
        LOGGER.warning("fastapi tracing instrumentation skipped: %s", exc)

    LOGGER.info("tracing configured for %s via %s", service_name, endpoint)
    return True


def current_trace_id() -> str | None:
    try:
        from opentelemetry import trace
    except Exception:
        return None

    span = trace.get_current_span()
    context = span.get_span_context()
    if context is None or not context.is_valid:
        return None
    return f"{context.trace_id:032x}"


__all__ = [
    "configure_tracing",
    "current_trace_id",
    "extract_envelope_trace_context",
    "extract_w3c_trace_context",
    "inject_envelope_trace_context",
    "inject_w3c_trace_context",
]
