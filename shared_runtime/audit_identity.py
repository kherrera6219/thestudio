"""Who asked, by the key they used: the name and the id that logs and the activity log carry.

A key id is a fingerprint. It is the same every time, tells two keys apart, and does not help
anyone to find the key: it is 12 hex digits of an HMAC keyed with the key itself, and the
studio's own keys are 256 random bits. It proves which key was used, never which person.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from typing import Final

# The gateway names the caller to the orchestrator with these. They count only next to the
# internal service key, and the gateway never passes on what a client sent under these names.
ACTOR_HEADER: Final[str] = "x-studio-actor"
KEY_ID_HEADER: Final[str] = "x-studio-key-id"
REQUEST_ID_HEADER: Final[str] = "x-request-id"

ADMIN: Final[str] = "admin key"
CONSOLE: Final[str] = "console key"
READ_ONLY: Final[str] = "read-only key"
EXTRA: Final[str] = "extra key"
ROLE_KEY: Final[str] = "crew role key"
SIGNED_IN: Final[str] = "signed-in user"
NO_CHECK: Final[str] = "nobody (key check is off)"
STUDIO: Final[str] = "the studio"

_NAMES: Final[frozenset[str]] = frozenset(
    {ADMIN, CONSOLE, READ_ONLY, EXTRA, ROLE_KEY, SIGNED_IN, NO_CHECK}
)
_KEY_ID: Final[re.Pattern[str]] = re.compile(r"(?:[0-9a-f]{12})?")
_REQUEST_ID: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9._:-]{1,128}")


@dataclass(frozen=True)
class Actor:
    """A key by its name and id. The studio itself has no key id."""

    name: str
    key_id: str = ""

    @property
    def label(self) -> str:
        """For records that hold one text: ``console key 1a2b3c4d5e6f``."""
        return f"{self.name} {self.key_id}".strip()


SYSTEM: Final[Actor] = Actor(STUDIO)


def key_id(secret: str) -> str:
    """The fingerprint of a key, or of who an identity provider says someone is."""
    digest = hmac.new(secret.encode("utf-8"), b"thestudio/key-id/v1", hashlib.sha256)
    return digest.hexdigest()[:12]


def actor_from_headers(name: str | None, identifier: str | None) -> Actor | None:
    """The caller the gateway named, or None when the headers are not of its making."""
    if name in _NAMES and _KEY_ID.fullmatch(identifier or ""):
        return Actor(name, identifier or "")
    return None


_READABLE: Final[str] = "23456789abcdefghjkmnpqrstvwxyz"  # nothing that reads like something else


def new_request_id() -> str:
    """A reference number that a person can read out: ``k7f3-92qd-4m8x``."""
    drawn = "".join(secrets.choice(_READABLE) for _ in range(12))
    return f"{drawn[:4]}-{drawn[4:8]}-{drawn[8:]}"


def clean_request_id(value: str | None) -> str:
    """A caller's own request id when it is a plain token, else an empty text."""
    candidate = (value or "").strip()
    return candidate if _REQUEST_ID.fullmatch(candidate) else ""
