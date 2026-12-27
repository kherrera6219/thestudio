"""known_secrets.py: refuse to start with a password that anyone can look up.

The examples and the local-development defaults are in the public repository, so in staging
and production a service that finds one of them in its settings stops with a clear message.
The desktop app replaces them by itself (``electron/service-passwords.ts``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from typing import Final
from urllib.parse import unquote, urlsplit

from . import environments

LOGGER = logging.getLogger(__name__)

# Compared without upper and lower case. electron/service-passwords.ts has the same list.
KNOWN_PASSWORDS: Final[frozenset[str]] = frozenset(
    {
        "admin",
        "changeme",
        "minioadmin",
        "minioadmin123",
        "password",
        "postgres",
        "ratelimit-default",
        "redis",
        "secret",
        "ci-internal-service-key",
        "ci-admin-key",
    }
)
_KNOWN_START: Final[re.Pattern[str]] = re.compile(r"change[_-]?(me|in)|ci_dev_", re.IGNORECASE)


def is_known(value: str) -> bool:
    """Whether a password or key is one from the examples, the defaults or the CI files."""
    value = value.strip()
    return value.lower() in KNOWN_PASSWORDS or _KNOWN_START.match(value) is not None


def url_password(url: str) -> str:
    """The password inside a connection address, or nothing."""
    try:
        return unquote(urlsplit(url).password or "")
    except ValueError:
        return ""


def list_keys(extra_keys: str) -> list[str]:
    """The keys of ``key=role1,role2;otherkey=role3``."""
    return [entry.split("=", 1)[0].strip() for entry in extra_keys.split(";") if entry.strip()]


def refuse_known(environment: str, settings: Mapping[str, str | list[str]]) -> None:
    """Stop the service in staging and production when a setting holds a known password.

    The desktop app is only told about it: a refusal would lock the person out, and the app
    replaces such a password by itself. The message names the settings, never their values.
    """
    if environments.canonical(environment) == environments.DEVELOPMENT:
        return
    known = sorted(
        name
        for name, value in settings.items()
        if any(is_known(item) for item in ([value] if isinstance(value, str) else value))
    )
    if known and not environments.is_strict(environment):
        LOGGER.warning(
            "well-known passwords in %s; the desktop app makes new ones when it starts",
            ", ".join(known),
        )
        return
    if known:
        raise RuntimeError(
            f"ENVIRONMENT={environment.strip()} must not use default or well-known passwords. "
            f"Give each of these a value of its own (openssl rand -hex 32): {', '.join(known)}"
        )
