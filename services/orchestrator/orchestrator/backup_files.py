"""backup_files.py: the files of a backup, and the media that several backups share."""

from __future__ import annotations

import hashlib
import os
import re
import threading
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Final

# Everything in the backup's own folder: written before 2026-12-26, and without media today.
WHOLE_FOLDER: Final[int] = 1
POOL: Final[str] = "media-pool"

_SHA256: Final[re.Pattern[str]] = re.compile(r"[0-9a-f]{64}")

_CHUNK: Final[int] = 1024 * 1024

# Set when the studio shuts down: a copy in a thread can't be cancelled, so it asks.
stop_signal: ContextVar[threading.Event | None] = ContextVar("backup_stop", default=None)


class BackupError(RuntimeError):
    """A backup or a restore could not be done; the text is written for a person."""


def go_on() -> None:
    """Called between two files. Raises when the studio is shutting down."""
    stop = stop_signal.get()
    if stop is not None and stop.is_set():
        raise BackupError("it was cut short because theStudio was shut down")


def blocks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as handle:
        while block := handle.read(_CHUNK):
            yield block


def is_right(path: Path, sha256: str) -> bool:
    return path.is_file() and digest(path) == sha256


def digest(path: Path) -> str:
    digest = hashlib.sha256()
    for block in blocks(path):
        digest.update(block)
    return digest.hexdigest()


def to_disk(out: Any) -> None:
    """Wait until the disk has it: a manifest must never name a file that a crash emptied."""
    out.flush()
    os.fsync(out.fileno())


def pool_file(root: Path, sha256: str) -> Path:
    if not _SHA256.fullmatch(sha256):
        raise BackupError("this backup is damaged (its manifest names no valid media file)")
    return root / POOL / sha256[:2] / sha256


def media_file(folder: Path, manifest: dict[str, Any], item: dict[str, Any]) -> Path:
    """Where one media file of a backup is, in either format."""
    if manifest["format"] == WHOLE_FOLDER:
        return folder / "media" / str(item["file"])
    return pool_file(folder.parent, str(item["sha256"]))


def is_whole(path: Path, size: int) -> bool:
    try:
        return path.stat().st_size == size
    except OSError:
        return False
