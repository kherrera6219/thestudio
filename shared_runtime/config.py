"""config.py: the only place that reads the environment.

Each function reads a setting of ``settings_catalog.py`` when it is called, with its type:

    config.number("STUDIO_JOB_LEASE_SECONDS")

A value that can't be used counts as not set (a number outside its range becomes the nearest
one). Nothing is logged here: every service calls ``check_at_start`` once, which names each
such setting, its value (never a secret's) and what is used instead. In staging and
production, and in development with ``STUDIO_STRICT_SETTINGS=on``, the service stops there.

``tests/shared_runtime/test_settings_catalog.py`` fails on ``os.getenv`` anywhere else, and on
a setting that is read but not defined, or read by a service it is not listed for.
"""

from __future__ import annotations

import difflib
import json
import logging
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from . import environments
from .settings_catalog import RETIRED, SERVICES, SETTINGS, Setting, is_known

LOGGER = logging.getLogger(__name__)

STRICT_SWITCH: Final = "STUDIO_STRICT_SETTINGS"
_ON: Final = frozenset({"1", "true", "yes", "on"})
_OFF: Final = frozenset({"0", "false", "no", "off"})
# Not all that Python reads as a number: "1_0" and full-width digits are typing mistakes.
_WHOLE: Final = re.compile(r"[+-]?[0-9]+")
_NUMBER: Final = re.compile(r"[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
_USERINFO: Final = re.compile(r"(://[^:/@\s]*:)[^@/\s]+(@)")
_LONGEST_SHOWN: Final = 80


class SettingsError(RuntimeError):
    """Settings the service must not start with."""


@dataclass(frozen=True, slots=True)
class Problem:
    """A setting that is not used as it was written."""

    name: str
    # None for a secret, whose value is never shown.
    value: str | None
    problem: str
    used: str
    # Stops a strict service. A name nobody knows does not.
    stops: bool = True

    def __str__(self) -> str:
        shown = "" if self.value is None else f' is "{self.value}"'
        end = "" if self.used.endswith("?") else "."
        return f"{self.name}{shown}: {self.problem}. {self.used[:1].upper()}{self.used[1:]}{end}"


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _raw(setting: Setting, env: Mapping[str, str]) -> str | None:
    """What is set, without spaces around it; None when nothing is."""
    value = env.get(setting.name)
    if value is None:
        return None
    value = value.strip()
    return value if value or setting.empty_counts else None


def text(name: str, default: str | None = None) -> str:
    """A text setting, or its default when it is not set."""
    setting = SETTINGS[name]
    value = _raw(setting, os.environ)
    if value is None:
        return setting.default if default is None else default
    return value


def _parsed(setting: Setting, value: str) -> float | None:
    """The number in a text, or None."""
    pattern = _WHOLE if setting.kind == "int" else _NUMBER
    if pattern.fullmatch(value) is None:
        return None
    found = float(value)
    return found if math.isfinite(found) else None


def _in_range(setting: Setting, value: float) -> float:
    if setting.least is not None:
        value = max(setting.least, value)
    if setting.most is not None:
        value = min(setting.most, value)
    return value


def number(name: str, default: float | None = None) -> float:
    """A number, brought into the setting's range."""
    setting = SETTINGS[name]
    fallback = float(setting.default) if default is None else default
    raw = _raw(setting, os.environ)
    value = None if raw is None else _parsed(setting, raw)
    if value is None:
        return fallback
    nearest = _in_range(setting, value)
    return nearest if nearest == value or setting.nearest else fallback


def integer(name: str, default: int | None = None) -> int:
    """A whole number, brought into the setting's range."""
    return int(number(name, default))


def flag(name: str) -> bool:
    """A setting that is on or off."""
    setting = SETTINGS[name]
    value = (_raw(setting, os.environ) or "").lower()
    if value in _ON:
        return True
    return False if value in _OFF else setting.default in _ON


def choice(name: str) -> str:
    """One of the setting's choices."""
    setting = SETTINGS[name]
    value = _match_choice(setting, _raw(setting, os.environ) or "")
    return setting.default if value is None else value


def _match_choice(setting: Setting, value: str) -> str | None:
    return next((c for c in setting.choices if c.lower() == value.lower()), None)


def role_secret(name: str) -> str:
    """A setting whose name is made from a role, empty when it is not set."""
    if not is_known(name):
        raise KeyError(name)
    return os.environ.get(name, "").strip()


# ---------------------------------------------------------------------------
# Checking
# ---------------------------------------------------------------------------


def _expected(setting: Setting, value: str) -> str | None:
    """What a value should have been, or None when it is fine."""
    match setting.kind:
        case "environment":
            if not environments.known(value):
                return f"it must be one of {', '.join(environments.ENVIRONMENTS)}"
        case "bool":
            if value.lower() not in _ON | _OFF:
                return "it must be on or off"
        case "choice":
            if _match_choice(setting, value) is None:
                return f"it must be one of {', '.join(setting.choices)}"
        case "json":
            try:
                usable = isinstance(json.loads(value), dict)
            except ValueError, RecursionError:
                usable = False
            if not usable:
                return "it must be a JSON object"
        case "int" | "number":
            found = _parsed(setting, value)
            if found is None:
                return f"it must be a {'whole ' if setting.kind == 'int' else ''}number"
            if _in_range(setting, found) != found:
                return f"it must be {_range(setting)}"
        case "text":
            if setting.pattern and re.fullmatch(setting.pattern, value) is None:
                return f"it must be {setting.expected}"
    return None


def _range(setting: Setting) -> str:
    least, most = setting.least, setting.most
    if least is not None and most is not None:
        return f"from {least:g} to {most:g}"
    return f"{least:g} or more" if least is not None else f"{most:g} or less"


def _used(setting: Setting, value: str) -> str:
    if setting.if_bad:
        return setting.if_bad
    found = _parsed(setting, value) if setting.kind in {"int", "number"} else None
    if found is not None and setting.nearest:
        return f"{_in_range(setting, found):g} is used"
    return f"the default is used ({setting.default or 'not set'})"


def shown(value: str) -> str:
    """A value for a log line: on one line, not too long, and without the password of an address."""
    value = _USERINFO.sub(r"\1***\2", " ".join(value.split()))
    return value if len(value) <= _LONGEST_SHOWN else f"{value[:_LONGEST_SHOWN]}..."


def check_value(name: str, value: str) -> Problem | None:
    """What is wrong with one setting's value, or None."""
    setting = SETTINGS[name]
    value = value.strip()
    if not value or (expected := _expected(setting, value)) is None:
        return None
    return Problem(name, None if setting.secret else shown(value), expected, _used(setting, value))


def unknown_name(name: str) -> Problem | None:
    """A ``STUDIO_`` setting nobody reads, with the one that was probably meant."""
    if not name.startswith("STUDIO_") or is_known(name):
        return None
    if name in RETIRED:
        return Problem(name, None, f"nothing reads it since {RETIRED[name]}", "remove it", False)
    near = difflib.get_close_matches(name, SETTINGS, n=1, cutoff=0.8)
    hint = f"did you mean {near[0]}?" if near else "it has no effect"
    return Problem(name, None, "theStudio has no setting of this name", hint, False)


def problems(service: str, env: Mapping[str, str] | None = None) -> list[Problem]:
    """Every setting of a service that is not used as it was written."""
    if service not in SERVICES:
        raise ValueError(service)
    env = os.environ if env is None else env
    found = [
        problem
        for setting in SETTINGS.values()
        if service in setting.services
        and (problem := check_value(setting.name, env.get(setting.name, "")))
    ]
    return found + [problem for name in sorted(env) if (problem := unknown_name(name))]


def is_strict() -> bool:
    """Whether a value that can't be used stops the service. Never in the desktop app, which
    must not lock the person out: there the console shows it."""
    name = environments.current()
    if name == environments.DESKTOP:
        return False
    return environments.is_strict(name) or flag(STRICT_SWITCH)


def check_at_start(service: str) -> list[Problem]:
    """Log what is wrong with a service's settings. Raises ``SettingsError`` when strict."""
    found = problems(service)
    for problem in found:
        LOGGER.warning("setting %s", problem)
    stopping = [str(problem) for problem in found if problem.stops]
    if stopping and is_strict():
        raise SettingsError(
            f"{service} does not start with settings it can't use:\n- " + "\n- ".join(stopping)
        )
    return found


def refuse(reasons: list[str]) -> None:
    """Stop a staging or production service that would run with weak settings.

    Elsewhere this does nothing: development is free, and the desktop app must never lock
    the person out.
    """
    name = environments.current()
    if reasons and environments.is_strict(name):
        raise SettingsError(
            f"ENVIRONMENT={name} does not start with these settings:\n- " + "\n- ".join(reasons)
        )


def for_support() -> dict[str, str]:
    """How the settings are set, for a report that someone else may read.

    A value is told only when the studio defines the possible ones: on, a number, a choice.
    Free text, such as a folder with a person's name in it, only says that it is set.
    """
    return {
        name: words
        for name, value in sorted(os.environ.items())
        if name in SETTINGS and (words := _without_words(SETTINGS[name], value.strip()))
    }


def _without_words(setting: Setting, value: str) -> str:
    if not value:
        return ""
    if setting.secret:
        return "set"
    if value == setting.default:
        return "the default"
    if _expected(setting, value) is not None:
        return "a value that can't be used"
    match setting.kind:
        case "bool":
            return "on" if value.lower() in _ON else "off"
        case "environment":
            return environments.current()
        case "choice":
            return next(choice for choice in setting.choices if choice.lower() == value.lower())
        case "int" | "number":
            return f"{_parsed(setting, value):g}"
    return "set"


def problems_for_support(service: str) -> list[str]:
    """The problems of a service's settings, without anything that a person typed."""
    told = []
    for problem in problems(service):
        known = problem.name in SETTINGS or problem.name in RETIRED
        name = problem.name if known else "A name theStudio does not know"
        told.append(str(Problem(name, None, problem.problem, problem.used)))
    return told
