"""The version and build of theStudio that a service was made from."""

from __future__ import annotations

import os
from typing import Final

# Written by scripts/sync_version.py from pyproject.toml. Don't edit it here.
VERSION: Final[str] = "2.4.0"

UNKNOWN_BUILD: Final[str] = "unknown"


def build_commit() -> str:
    """The git commit baked into the image (build arg ``APP_COMMIT``), or ``unknown``."""
    return os.getenv("APP_COMMIT", "").strip() or UNKNOWN_BUILD


def build_info() -> dict[str, str]:
    """What the desktop app compares with itself to find services left over from another build."""
    return {"version": VERSION, "build": build_commit()}
