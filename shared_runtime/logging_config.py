"""Shared logging configuration.

Each service calls ``configure_logging(service_name)`` once at import time,
before uvicorn initializes its own loggers. The output format is controlled
by the ``LOG_FORMAT`` env var:

- ``plain`` (default): human-readable one-line-per-record output
- ``json``: one JSON object per record, suitable for log aggregators

Every line written while a request or a job is worked on carries its reference number
(``reference.py``): ``request_id`` in JSON, ``[ref ...]`` in plain text.

Log level comes from ``LOG_LEVEL`` (default ``INFO``). Audit lines (``audit_log``) are
written at every level, in either format, and there is no setting that turns them off.

Stdlib-only — no new dependency.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from shared_runtime.pii_guard import redact_pii

from . import config, recent_errors, reference
from .audit_identity import clean_request_id

_STANDARD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "taskName",
        "message",
        "asctime",
    }
)

_SENSITIVE_FIELD_NAMES = frozenset(
    {
        "api_key",
        "authorization",
        "cookie",
        "password",
        "passwd",
        "secret",
        "set_cookie",
        "token",
    }
)
_REDACTED_CREDENTIAL = "[REDACTED-CREDENTIAL]"


def _redact_text(value: str) -> str:
    redacted, _ = redact_pii(value)
    return redacted


def _redact_log_value(value: Any, *, field_name: str | None = None, depth: int = 0) -> Any:
    if field_name and field_name.lower().replace("-", "_") in _SENSITIVE_FIELD_NAMES:
        return _REDACTED_CREDENTIAL
    if isinstance(value, str):
        return _redact_text(value)
    if depth >= 8:
        return _redact_text(repr(value))
    if isinstance(value, dict):
        return {
            str(key): _redact_log_value(item, field_name=str(key), depth=depth + 1)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_log_value(item, depth=depth + 1) for item in value]
    return value


class TraceIdFilter(logging.Filter):
    """Inject the current OTEL trace/span IDs onto every log record.

    Attaching the IDs as record attributes lets the JSON formatter emit them
    as top-level fields, so aggregated logs can be correlated to OTEL traces.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Attach trace and span identifiers to one log record."""
        try:
            from opentelemetry import trace
        except Exception:
            record.trace_id = "0" * 32
            record.span_id = "0" * 16
            return True

        span = trace.get_current_span()
        ctx = span.get_span_context()
        if (
            ctx is not None
            and getattr(ctx, "is_valid", False)
            and hasattr(ctx, "trace_id")
            and hasattr(ctx, "span_id")
        ):
            record.trace_id = format(ctx.trace_id, "032x")
            record.span_id = format(ctx.span_id, "016x")
        else:
            record.trace_id = "0" * 32
            record.span_id = "0" * 16
        return True


class ReferenceFilter(logging.Filter):
    """Put the reference number of the request or job on each log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Read it where the line is written: a handler may run elsewhere."""
        if not getattr(record, "request_id", ""):
            record.request_id = reference.current.get()
        return True


class JsonFormatter(logging.Formatter):
    """Format log records as one JSON object per line."""

    def __init__(self, service_name: str) -> None:
        super().__init__()
        self._service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        """Serialize one log record as redacted JSON."""
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "service": self._service_name,
            "trace_id": getattr(record, "trace_id", "0" * 32),
            "span_id": getattr(record, "span_id", "0" * 16),
            # As it is: some look like a key, and it is made to be searched for.
            "request_id": clean_request_id(str(getattr(record, "request_id", ""))),
            "message": _redact_text(record.getMessage()),
        }
        if record.exc_info:
            payload["exc"] = _redact_text(self.formatException(record.exc_info))
        # Surface any user-provided extra={} fields, but never overwrite core keys.
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key in payload:
                continue
            if key.startswith("_"):
                continue
            value = _redact_log_value(value, field_name=key)
            try:
                json.dumps(value)
            except TypeError, ValueError:
                value = _redact_text(repr(value))
            payload[key] = value
        return json.dumps(payload, ensure_ascii=False)


class PiiRedactingFormatter(logging.Formatter):
    """Redact PII and credentials from fully rendered plain-text records."""

    def format(self, record: logging.LogRecord) -> str:
        """Format and redact one plain-text log record."""
        text = _redact_text(super().format(record))
        found = clean_request_id(str(getattr(record, "request_id", "")))
        if not found:
            return text
        first, *more = text.split("\n", 1)  # a trace goes on below its line
        return "\n".join([f"{first} [ref {found}]", *more])


AUDIT_LOGGER_NAME = "thestudio.audit"
_AUDIT_FIELDS = "audit_fields"
_PLAIN_VALUE = re.compile(r"[A-Za-z0-9._:/{}()+-]+")


def audit_log(event: str, **fields: Any) -> None:
    """Write one audit line. The caller passes only what may be read by anyone with the logs.

    Fields are written as they are, not redacted: a fingerprint or a hash looks like a key.
    """
    if "request_id" not in fields and (found := reference.current.get()):
        fields["request_id"] = found
    logging.getLogger(AUDIT_LOGGER_NAME).info(
        "%s %s", event, _as_pairs(fields), extra={_AUDIT_FIELDS: {"event": event, **fields}}
    )


def _as_pairs(fields: dict[str, Any]) -> str:
    """``method=GET status=200``; anything unusual is quoted, so a line stays one line."""
    return " ".join(
        f"{key}={text if _PLAIN_VALUE.fullmatch(text) else json.dumps(text)}"
        for key, text in ((key, str(value)) for key, value in fields.items())
    )


class _AuditJsonFormatter(logging.Formatter):
    def __init__(self, service_name: str) -> None:
        super().__init__()
        self._service_name = service_name

    def format(self, record: logging.LogRecord) -> str:
        fields = getattr(record, _AUDIT_FIELDS, {"event": record.getMessage()})
        return json.dumps(
            {
                "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "service": self._service_name,
                "message": "audit",
                "audit": True,
                **fields,
            },
            default=str,
        )


class _StdoutHandler(logging.StreamHandler):
    """Writes to what ``sys.stdout`` is now, not to what it was at startup."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self) -> Any:
        return sys.stdout


def _configure_audit(service_name: str, log_format: str) -> None:
    handler = _StdoutHandler()
    if log_format == "json":
        handler.setFormatter(_AuditJsonFormatter(service_name))
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s AUDIT %(message)s", datefmt="%Y-%m-%dT%H:%M:%S%z")
        )
    logger = logging.getLogger(AUDIT_LOGGER_NAME)
    logger.handlers[:] = [handler]
    logger.setLevel(logging.INFO)
    # Its own way out, so the root logger's level and redaction do not apply.
    logger.propagate = False


def configure_logging(service_name: str) -> None:
    """Wire the root logger to stdout with either plain or JSON formatting.

    Safe to call multiple times; subsequent calls replace the root handler.
    """

    log_format = config.choice("LOG_FORMAT")
    log_level = config.choice("LOG_LEVEL")

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(ReferenceFilter())
    if log_format == "json":
        handler.addFilter(TraceIdFilter())
        handler.setFormatter(JsonFormatter(service_name=service_name))
    else:
        handler.setFormatter(
            PiiRedactingFormatter(
                fmt="%(asctime)s %(levelname)s %(name)s: %(message)s",
                datefmt="%Y-%m-%dT%H:%M:%S%z",
            )
        )

    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
    root.addHandler(recent_errors.HANDLER)
    root.setLevel(log_level)
    # The server's own lines, such as a crash, go the same way and get the same fields.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server = logging.getLogger(name)
        server.handlers.clear()
        server.propagate = True
    _configure_audit(service_name, log_format)
