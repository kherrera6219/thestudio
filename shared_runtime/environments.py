"""environments.py: the four places theStudio can run, by the one name each has.

- ``development``: a checkout on a developer's PC, and CI. Anything goes.
- ``desktop``: the installed Windows app. Nothing may lock the person out, so problems are
  told and repaired (``electron/service-passwords.ts``), never refused.
- ``staging`` and ``production``: a server that others reach. A service that finds a weak
  setting stops at the start and names it.
"""

from __future__ import annotations

import os
from typing import Final

DEVELOPMENT: Final = "development"
DESKTOP: Final = "desktop"
STAGING: Final = "staging"
PRODUCTION: Final = "production"
ENVIRONMENTS: Final = (DEVELOPMENT, DESKTOP, STAGING, PRODUCTION)

# Names that earlier versions and habits use.
_ALIASES: Final = {
    "": DEVELOPMENT,
    "dev": DEVELOPMENT,
    "local": DEVELOPMENT,
    "test": DEVELOPMENT,
    "stage": STAGING,
    "prod": PRODUCTION,
}


def known(name: str) -> bool:
    """Whether the text names an environment."""
    text = name.strip().lower()
    return text in ENVIRONMENTS or text in _ALIASES


def canonical(name: str) -> str:
    """The environment a text means. One nobody knows counts as production: a typing
    mistake must not open a server up."""
    text = name.strip().lower()
    text = _ALIASES.get(text, text)
    return text if text in ENVIRONMENTS else PRODUCTION


def current() -> str:
    """The environment this process runs in (``ENVIRONMENT``)."""
    return canonical(os.getenv("ENVIRONMENT", ""))


def is_strict(name: str) -> bool:
    """Whether an environment refuses weak settings instead of only telling about them."""
    return canonical(name) in {STAGING, PRODUCTION}
