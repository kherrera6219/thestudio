"""settings_report.py: what the console shows about settings.

The environment, the settings that are not used as they were written, and the temporary
switches (``flags.py``). Never a secret's value.
"""

from __future__ import annotations

from pydantic import BaseModel

from . import config, environments, flags


class SettingsProblem(BaseModel):
    """A setting that is not used as it was written."""

    services: list[str]
    name: str
    # Null for a secret, and for a name nobody knows.
    value: str | None
    problem: str
    used: str


class SettingsSwitch(BaseModel):
    """One temporary switch."""

    name: str
    on: bool
    default: bool
    purpose: str
    owner: str
    ends: str


class SettingsReport(BaseModel):
    """The state of the settings."""

    environment: str
    # Whether a service stops at a setting it can't use, instead of warning.
    strict: bool
    problems: list[SettingsProblem]
    switches: list[SettingsSwitch]


def report(service: str) -> SettingsReport:
    """How things stand for the service that asks."""
    return SettingsReport(
        environment=environments.current(),
        strict=config.is_strict(),
        problems=[
            SettingsProblem(
                services=[service],
                name=found.name,
                value=found.value,
                problem=found.problem,
                used=found.used,
            )
            for found in config.problems(service)
        ],
        switches=[
            SettingsSwitch(
                name=switch.name,
                on=flags.is_on(switch.name),
                default=flags.default_of(switch),
                purpose=switch.purpose,
                owner=switch.owner,
                ends=switch.ends.isoformat(),
            )
            for switch in flags.SWITCHES
        ],
    )


def add_problems(first: SettingsReport, second: SettingsReport) -> SettingsReport:
    """The first report with the second one's problems; the same one is told once."""
    merged = [problem.model_copy(deep=True) for problem in first.problems]
    for problem in second.problems:
        same = next((p for p in merged if (p.name, p.value) == (problem.name, problem.value)), None)
        if same is None:
            merged.append(problem)
        else:
            same.services += [s for s in problem.services if s not in same.services]
    return first.model_copy(update={"problems": merged})
