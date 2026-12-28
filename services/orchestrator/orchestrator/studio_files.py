"""studio_files.py: whose stored file is it, and may a production still use it.

A production's files are stored under ``productions/<its id>/``. A later episode of a series
can use an earlier one's picture: its asset row then points at the other production's file. So
a file belongs to one production and can be used by several, and it goes when the owner was
deleted for good (``studio_deletion``) and nobody uses it any more.
"""

from __future__ import annotations

from typing import Any, Final

# Taken after the production's row. Shared: about to use another production's file.
# Exclusive: about to delete a production, and with it the files that nobody uses.
_LOCK_KEY: Final[int] = 0x57D10_F11E5  # "studio files"
ROOT: Final[str] = "productions/"


class FileGone(LookupError):
    """The file belonged to a production that was deleted, so nobody can start using it."""


def key_of(uri: str) -> str:
    """The object store key in an ``s3://bucket/key`` uri; empty for anything else."""
    return uri.split("/", 3)[3] if uri.startswith("s3://") and uri.count("/") >= 3 else ""


def owner_of(uri: str) -> str:
    """The production that made the file; empty when it is not a production's file."""
    key = key_of(uri)
    return key.split("/")[1] if key.startswith(ROOT) and key.count("/") >= 2 else ""


def lock_all(cur: Any) -> None:
    """Before a production is deleted: no other one can start to use its files now."""
    cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))


def check_not_deleted(cur: Any, production_id: str, uri: str) -> None:
    """Raise ``FileGone`` when ``uri`` is a deleted production's file that nobody kept.

    Such a file is deleted at any moment. While another production uses it, it stays, and more
    can use it.
    """
    owner = owner_of(uri)
    if owner in {"", production_id}:
        return
    cur.execute("SELECT pg_advisory_xact_lock_shared(%s)", (_LOCK_KEY,))
    cur.execute(
        """
        SELECT 1 FROM studio_deleted_productions WHERE production_id = %s
          AND NOT EXISTS (SELECT 1 FROM production_assets WHERE uri = %s)
        """,
        (owner, uri),
    )
    if cur.fetchone():
        raise FileGone("this file belonged to a production that was deleted")
