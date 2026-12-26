"""flags.py: switches that are meant to go away.

A switch turns something new, or something under trial, on or off without a new release. It
is for a while only: each has an owner and an end date, and the tests fail once that day has
passed. Then the thing stays and the switch goes, or the other way round. Something people
choose for good is a normal setting (``settings_catalog.py``) and not in this list.

What a switch does and its default are in its setting. Settings in the console shows the list.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

from . import config
from .settings_catalog import SETTINGS


@dataclass(frozen=True, slots=True)
class Switch:
    """One temporary switch: a setting that is on or off, with an end."""

    name: str
    owner: str
    purpose: str
    ends: date


SWITCHES: Final[tuple[Switch, ...]] = (
    Switch(
        config.STRICT_SWITCH,
        owner="platform",
        purpose="Stops a service in development too when a setting has a value it can't use. "
        "From the next release on this is how it always works, and the switch goes.",
        ends=date(2027, 6, 30),
    ),
    Switch(
        "STUDIO_COLOR_MATCH",
        owner="render",
        purpose="Evens out small color differences between shots of one place. Turn it off if it "
        "harms a film; when no film needed that, it stays on for good.",
        ends=date(2027, 6, 30),
    ),
    Switch(
        "LLM_SAFETY_BLOCK_ENABLED",
        owner="safety",
        purpose="Blocks model answers that are flagged as unsafe instead of only noting them. On "
        "trial until it is clear how often it stops harmless text.",
        ends=date(2027, 6, 30),
    ),
)
_BY_NAME: Final = {switch.name: switch for switch in SWITCHES}


def is_on(name: str) -> bool:
    """Whether a switch is on now. Only for the names in ``SWITCHES``."""
    return config.flag(_BY_NAME[name].name)


def default_of(switch: Switch) -> bool:
    """Whether a switch is on when nobody sets it."""
    return SETTINGS[switch.name].default == "on"


def expired(today: date) -> list[Switch]:
    """The switches whose last day has passed."""
    return [switch for switch in SWITCHES if today > switch.ends]
