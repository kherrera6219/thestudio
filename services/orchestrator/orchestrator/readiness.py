"""What the orchestrator keeps about itself while it runs, and what answers right now."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Final

from fastapi import FastAPI

from shared_runtime import config
from shared_runtime.api_error_answers import ApiProblem

from . import object_store
from .protocol import EnvelopeValidator, ProtocolValidationError
from .runtime import ensure_runtime_ready
from .settings import load_settings

LOGGER = logging.getLogger(__name__)

DATABASE_AWAY = "The studio's database is not answering. Try again shortly."
DATABASE_RETRY_AFTER = "5"  # seconds; an outage shows, and clears, within about that


_AT_START: Final[dict[str, Any]] = {
    "redis": None,
    "redis_ready": False,
    "db_ready": False,
    "self_heal_task": None,
    "agent_heartbeat_task": None,
    "protocol_bus_consumer_task": None,
    "protocol_bus_consumer": None,
    "protocol_ready": False,
    "protocol_error": None,
    "envelope_validator": None,
}


def initialize_app_state(app: FastAPI) -> None:
    """Fill in what the state still lacks. What is there already stays as it is."""
    if getattr(app.state, "settings", None) is None:
        app.state.settings = load_settings()
    if getattr(app.state, "startup_lock", None) is None:
        app.state.startup_lock = asyncio.Lock()
    for name, value in _AT_START.items():
        if getattr(app.state, name, None) is None:
            setattr(app.state, name, value)

    if not app.state.protocol_ready and app.state.envelope_validator is None:
        try:
            app.state.envelope_validator = EnvelopeValidator.load(app.state.settings)
            app.state.protocol_ready = True
            app.state.protocol_error = None
        except ProtocolValidationError as exc:
            app.state.protocol_ready = False
            app.state.protocol_error = type(exc).__name__
            LOGGER.error("the message rules can't be used: %s", exc)
        except Exception as exc:  # pragma: no cover - deployment misconfiguration
            # A malformed/unreadable schema or topics file must not crash the
            # process at import or startup — degrade to not-ready and let the
            # self-heal loop retry so the orchestrator can still serve /health.
            app.state.protocol_ready = False
            # /health shows this; what went wrong and where stays in the log.
            app.state.protocol_error = type(exc).__name__
            LOGGER.error("failed to load envelope validator at startup: %s", exc)


async def ensure_db_ready(app: FastAPI) -> tuple[bool, bool]:
    initialize_app_state(app)
    redis_ready, db_ready = await ensure_runtime_ready(app)
    if not db_ready:
        message = getattr(app.state, "db_message", None)
        raise ApiProblem(
            503,
            message or DATABASE_AWAY,
            code="database_unavailable",
            headers={"Retry-After": DATABASE_RETRY_AFTER},
        )
    return redis_ready, db_ready


async def run_bounded_probe(
    name: str,
    fn: Any,
    *args: Any,
    timeout_seconds: float,
    default: Any = False,
    optional: bool = False,
) -> Any:
    """What ``fn`` finds, or ``default``. An ``optional`` service may be missing: no warning."""
    bound = max(1.0, float(timeout_seconds or 3.0) + 0.5)
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, *args), timeout=bound)
    except TimeoutError:
        level = logging.DEBUG if optional else logging.WARNING
        LOGGER.log(level, "readiness probe %s timed out after %.2fs", name, bound)
        return default
    except Exception as exc:
        LOGGER.debug("readiness probe %s failed: %s", name, exc)
        return default


def _probe_jaeger() -> bool | None:
    from shared_runtime.trace_export import answers

    return answers(config.text("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"))


async def probe_jaeger_ready() -> bool | None:
    """Whether traces are kept; None when tracing is off or Jaeger is not installed."""
    if not config.flag("OTEL_TRACING_ENABLED"):
        return None
    ready: bool | None = await run_bounded_probe(
        "jaeger", _probe_jaeger, timeout_seconds=0.5, default=None, optional=True
    )
    return ready


async def probe_object_storage(settings: Any) -> bool | None:
    """Whether the media store answers; None when it is switched off."""
    if not getattr(settings, "object_storage_enabled", False):
        return None
    return bool(
        await run_bounded_probe(
            "object_storage",
            object_store.object_storage_ready,
            settings,
            timeout_seconds=float(getattr(settings, "object_storage_timeout_seconds", 5.0) or 5.0),
            default=False,
        )
    )
