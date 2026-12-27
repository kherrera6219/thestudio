"""The arithmetic of the activity log: hashes, the seal, and the signed export.

Every entry's hash covers its contents and the hash of the entry before it, so an entry that
is changed, removed or moved breaks the chain. Hashes can be computed by anyone who may write
to the database, so the newest hash is also sealed with a secret the database never sees.

An export is a text file with one JSON object per line: a header, the entries, and a seal: an
Ed25519 signature of every byte before it. The key pair is derived from the same secret; the
public half is in the file and its short name (``seal_id``) is on the Activity page.
Used by the orchestrator and by ``scripts/verify_audit_export.py``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Iterable, Mapping
from typing import Any, Final

GENESIS: Final[str] = "0" * 64
FORMAT: Final[str] = "thestudio-activity-log/1"
FIELDS: Final[tuple[str, ...]] = (
    "seq",
    "at",
    "actor",
    "key_id",
    "action",
    "production_id",
    "detail",
    "prev_hash",
)
_MAX_PROBLEMS: Final[int] = 20


def canonical(value: Any) -> bytes:
    """One spelling for one JSON value: sorted keys, no spaces, ASCII only."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def entry_hash(entry: Mapping[str, Any]) -> str:
    """The hash of an entry: its contents and the hash before it."""
    body = canonical({name: entry[name] for name in FIELDS})
    return hashlib.sha256(b"thestudio/activity/v1\n" + body).hexdigest()


class ChainCheck:
    """Reads entries in order and notes where the chain does not hold."""

    def __init__(self) -> None:
        self.seq = 0
        self.hash = GENESIS
        self.problems: list[str] = []

    def add(self, entry: Mapping[str, Any]) -> None:
        """Check the next entry against the ones before it."""
        seq = int(entry["seq"])
        expected = self.seq + 1
        if seq != expected:
            missing = f"entry {expected}" if seq == expected + 1 else f"entries before {seq}"
            self.note(f"{missing} missing or out of order")
        elif entry["prev_hash"] != self.hash:
            self.note(f"entry {seq} does not follow from the one before it")
        if entry_hash(entry) != entry["hash"]:
            self.note(f"entry {seq} was changed")
        self.seq, self.hash = seq, str(entry["hash"])

    def note(self, problem: str) -> None:
        """Keep a problem; only the first ones, the rest say the same."""
        if len(self.problems) < _MAX_PROBLEMS:
            self.problems.append(problem)


def check_chain(entries: Iterable[Mapping[str, Any]]) -> ChainCheck:
    """Check entries that are given oldest first."""
    check = ChainCheck()
    for entry in entries:
        check.add(entry)
    return check


# ---------------------------------------------------------------------------
# The seal
# ---------------------------------------------------------------------------


def derive(secret: str, purpose: str) -> bytes:
    """A 32-byte key for one purpose, so the secret itself is never used directly."""
    return hmac.new(secret.encode(), f"thestudio/activity/{purpose}".encode(), "sha256").digest()


def head_seal(secret: str, seq: int, newest_hash: str) -> str:
    """The seal on the end of the log."""
    message = canonical({"seq": seq, "hash": newest_hash})
    return hmac.new(derive(secret, "head"), message, "sha256").hexdigest()


def _signing_key(secret: str) -> Any:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.from_private_bytes(derive(secret, "export"))


def public_key(secret: str) -> str:
    """The public half of the key that signs exports, as hex."""
    return str(_signing_key(secret).public_key().public_bytes_raw().hex())


def seal_id(public: str) -> str:
    """The short name of a public key, to compare by eye: ``1a2b-3c4d-5e6f-7a8b``."""
    digest = hashlib.sha256(bytes.fromhex(public)).hexdigest()[:16]
    return "-".join(digest[i : i + 4] for i in range(0, 16, 4))


# ---------------------------------------------------------------------------
# The export
# ---------------------------------------------------------------------------


def _line(kind: str, content: Mapping[str, Any]) -> bytes:
    return canonical({"type": kind, **content}) + b"\n"


def export(secret: str, entries: list[dict[str, Any]], *, exported_at: str) -> bytes:
    """The whole log as signed JSON Lines."""
    header = {
        "format": FORMAT,
        "exported_at": exported_at,
        "entries": len(entries),
        "last_seq": entries[-1]["seq"] if entries else 0,
        "last_hash": entries[-1]["hash"] if entries else GENESIS,
        "public_key": public_key(secret),
    }
    body = _line("header", header) + b"".join(_line("entry", entry) for entry in entries)
    signature = _signing_key(secret).sign(_signed(body)).hex()
    return body + _line("seal", {"algorithm": "Ed25519", "signature": signature})


def _signed(body: bytes) -> bytes:
    return b"thestudio/activity-export/v1\n" + hashlib.sha256(body).digest()


def check_export(content: bytes, *, expected_seal: str = "") -> dict[str, Any]:
    """Check a file made by ``export``. ``problems`` is empty when it is whole and unchanged.

    Without ``expected_seal`` (the seal shown on the Activity page) the file is only proven
    to be unchanged since someone signed it, not that the studio did.
    """
    try:
        header, entries, seal, body = _read(content)
        found = seal_id(header["public_key"])
        check = check_chain(entries)
        if (header["entries"], header["last_seq"], header["last_hash"]) != (
            len(entries),
            check.seq,
            check.hash,
        ):
            check.note("the header does not match the entries")
        if not _signature_holds(header["public_key"], seal["signature"], body):
            check.note("the signature does not match: the file was changed after the export")
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return {
            "problems": [f"this is not a whole activity log export ({type(exc).__name__})"],
            "entries": [],
            "seal_id": "",
            "exported_at": "",
        }
    if expected_seal and expected_seal.strip().lower() != found:
        check.note(f"it was sealed by {found}, not by {expected_seal.strip().lower()}")
    return {
        "problems": check.problems,
        "entries": entries,
        "seal_id": found,
        "exported_at": header["exported_at"],
    }


def _read(content: bytes) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any], bytes]:
    lines = content.splitlines(keepends=True)
    rows = [json.loads(line) for line in lines]
    kinds = [row.pop("type") for row in rows]
    if kinds != ["header", *["entry"] * (len(rows) - 2), "seal"] or rows[0]["format"] != FORMAT:
        raise ValueError("unexpected lines")
    return rows[0], rows[1:-1], rows[-1], b"".join(lines[:-1])


def _signature_holds(public: str, signature: str, body: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public)).verify(
            bytes.fromhex(signature), _signed(body)
        )
    except InvalidSignature:
        return False
    return True
