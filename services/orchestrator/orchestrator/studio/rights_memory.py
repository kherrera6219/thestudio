"""Which sentences Legal's model has read and cleared, so none is paid for twice. Pure.

A shot's order is put together from the script, the brief and the style guide, and Legal
has read all three before anything is filmed. Reading every order again cost more than a
clip on a short film. An order is now read only for the sentences that are new in it: a
client's note, a reviewer's fix, a reworded line.

The memory lives as long as the process. After a restart ``studio_shoot`` fills it again
from the reviews that are stored with the production.
"""

from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from typing import Final

MAX_REMEMBERED: Final[int] = 50_000
_ENDS: Final[re.Pattern[str]] = re.compile(r"[.;:()\[\]\n|!?]+")
_read: OrderedDict[str, None] = OrderedDict()


def _sentences(text: str) -> list[tuple[str, str]]:
    """Each part of ``text`` between stops, with its key. Case and spacing don't matter."""
    found = []
    for part in _ENDS.split(text):
        words = " ".join(part.split()).strip(" ,\"'-")
        if any(letter.isalpha() for letter in words):
            found.append((hashlib.sha256(words.casefold().encode()).hexdigest(), words))
    return found


def remember(text: str) -> None:
    """Legal's model read all of ``text`` and found nothing in it."""
    for key, _words in _sentences(text):
        _read[key] = None
        _read.move_to_end(key)
    while len(_read) > MAX_REMEMBERED:
        _read.popitem(last=False)


def unread(text: str) -> str:
    """The sentences of ``text`` that Legal has not read; empty when it has read them all."""
    return ". ".join(words for key, words in _sentences(text) if key not in _read)


def forget() -> None:
    _read.clear()
