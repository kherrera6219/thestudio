"""One line of the Health page: what was looked at, how it is, and what to do about it.

Titles and details never hold a film's title, a prompt or the text of an error: the desktop
app may put them in a support file. A film is named by its id, and the console looks up the
title itself.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from . import recent_errors

State = Literal["ok", "warning", "critical", "unknown"]

# Compose's name of each service, and a person's.
SERVICES: Final[dict[str, str]] = {
    "orchestrator": "The studio service",
    "api-gateway": "The gateway",
    "postgres": "The database",
    "redis": "The live-update store",
    "object-store": "The media store",
    "render-worker": "The film renderer",
    "protocol-bus-mcp": "The crew's message bus",
    "jaeger": "The tracing service",
}
START: Final[str] = (
    "Choose Start studio in the menu of theStudio's icon next to the clock. If this stays, "
    "restart Docker Desktop."
)


def item(
    name: str,
    area: str,
    state: State,
    title: str,
    detail: str,
    fix: str | None = None,
    *,
    since: str | None = None,
    **more: Any,
) -> dict[str, Any]:
    """``more``: what helps the console, such as ``production_id``. Empty values are left out."""
    return {
        "id": name,
        "area": area,
        "state": state,
        "title": title,
        "detail": detail,
        "fix": fix,
        "since": since,
        **{key: value for key, value in more.items() if value},
    }


def service(
    name: str, answers: bool | None, *, version: str = "", expected: str = "", detail: str = ""
) -> dict[str, Any]:
    """``answers``: None when that can't be told. ``expected``: the version it should have."""
    label, key = SERVICES[name], f"service:{name}"
    if answers is None:
        return item(
            key,
            "services",
            "unknown",
            f"{label} can't be checked right now",
            detail or "The part that checks it does not answer.",
        )
    if not answers:
        state: State = "warning" if name == "jaeger" else "critical"
        return item(key, "services", state, f"{label} does not answer", detail, START)
    if version and expected and version != expected:
        return item(
            key,
            "services",
            "warning",
            f"{label} has another version than the rest",
            f"It runs {version}; the studio service runs {expected}.",
            "Quit theStudio and open it again, so that every part starts in the same version.",
            version=version,
        )
    words = f"Version {version}." if version else "It answers."
    return item(key, "services", "ok", f"{label} is running", words, version=version)


def errors(entries: list[tuple[float, str]], now: float) -> dict[str, Any]:
    """Errors of several services in one line. One request that failed in two counts once."""
    found = recent_errors.summary(entries, now)
    if not found["day"]:
        return item("errors", "errors", "ok", "No errors in the past day", "Nothing went wrong.")
    hour, day = found["hour"], found["day"]
    return item(
        "errors",
        "errors",
        "warning" if hour else "ok",
        f"{_count(hour)} in the past hour" if hour else "No errors in the past hour",
        f"{_count(day)} in the past day, since the studio started.",
        "If something you did failed, try it again. If it keeps failing, send the support "
        "file along with the newest reference number."
        if hour
        else None,
        since=found["last_at"],
        count=day,
        references=found["references"],
    )


def _count(number: int) -> str:
    return f"{number} error" if number == 1 else f"{number} errors"
