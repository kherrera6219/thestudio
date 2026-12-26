"""storage_paging.py: long lists in pages, newest first.

A page ends with a cursor: the time and id of its last row. The next page starts right after
that row, so rows added meanwhile neither shift it nor show twice.
"""

from __future__ import annotations

import base64
import binascii
from datetime import UTC, datetime
from typing import Any

from .studio.production_records import ProductionError


class BadCursor(ProductionError):
    """The cursor is not one this studio gave out."""


def encode(at: Any, row_id: str) -> str:
    """The cursor for the page after this row."""
    moment = at if isinstance(at, datetime) else datetime.fromisoformat(str(at))
    text = f"{moment.astimezone(UTC).isoformat(timespec='microseconds')}|{row_id}"
    return base64.urlsafe_b64encode(text.encode()).decode("ascii").rstrip("=")


def decode(cursor: str) -> tuple[datetime, str]:
    """The time and id in a cursor. ``BadCursor`` when it is not one of ours."""
    try:
        text = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, _, row_id = text.partition("|")
        moment = datetime.fromisoformat(at)
    except (ValueError, binascii.Error) as exc:
        raise BadCursor("this page address is not valid; start from the first page") from exc
    if not row_id or moment.tzinfo is None or "\x00" in row_id:
        raise BadCursor("this page address is not valid; start from the first page")
    return moment, row_id


def like(text: str) -> str:
    """``text`` anywhere in a column, for ``ILIKE``: its own wildcards are plain characters."""
    safe = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{safe}%"
