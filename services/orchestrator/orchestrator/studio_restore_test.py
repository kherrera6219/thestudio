"""studio_restore_test.py: prove that a backup can be restored, without touching the studio.

The newest backup is restored into a database of its own by the same code that a real restore
uses. That database is made for the test and dropped after it, by the owner's account, and the
running studio's account may not even open it. Checked on the way: every database file against
its checksum, every media file's presence and size, the checksums of some media files (others
each time), the number of rows in each table and the chain of the activity log.
"""

from __future__ import annotations

import copy
import logging
import re
import secrets
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Final

import psycopg
from psycopg import conninfo, sql

from . import backup_database, backup_files, migrations, storage_audit, studio_backup
from .backup_files import BackupError
from .settings import Settings
from .storage_core import db_connect

LOGGER = logging.getLogger(__name__)

SAMPLE_FILES: Final[int] = 25
SAMPLE_BYTES: Final[int] = 2_000_000_000
_PREFIX: Final[str] = "studio_restore_test_"
_NAME: Final[re.Pattern[str]] = re.compile(rf"{_PREFIX}[0-9a-f]{{8}}_\d{{14}}_[0-9a-f]{{6}}")


def _own_prefix(cur: Any) -> str:
    """Another studio on the same server has another prefix, so its test is left alone."""
    cur.execute("SELECT current_database()")
    return f"{_PREFIX}{zlib.crc32(str(cur.fetchone()[0]).encode()):08x}_"


def _drop(cur: Any, name: str) -> None:
    if not _NAME.fullmatch(name):
        raise RuntimeError(f"{name} is not a test database")
    cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@contextmanager
def scratch_database(settings: Settings) -> Iterator[Settings]:
    """An empty database for one test; the settings that come back lead only to it."""
    with db_connect(settings) as conn, conn.cursor() as cur:
        prefix = _own_prefix(cur)
        # One test runs at a time (the job's lease), so these are from one that broke off.
        cur.execute("SELECT datname FROM pg_database WHERE starts_with(datname, %s)", (prefix,))
        for (leftover,) in cur.fetchall():
            LOGGER.info("dropping %s, left by a test that broke off", leftover)
            _drop(cur, leftover)
        name = f"{prefix}{datetime.now(UTC):%Y%m%d%H%M%S}_{secrets.token_hex(3)}"
        try:
            cur.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name))
            )
        except psycopg.errors.InsufficientPrivilege as exc:
            raise BackupError(
                "the database's owner account may not make a database for the test"
            ) from exc
        try:
            cur.execute(
                sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name))
            )
            scratch = copy.copy(settings)
            url = conninfo.make_conninfo(settings.migration_postgres_url, dbname=name)
            # Both addresses: nothing that gets these settings can reach the real database.
            for field in (
                "migration_postgres_url_override",
                "migration_postgres_url",
                "postgres_url",
            ):
                if field in vars(scratch):
                    object.__setattr__(scratch, field, url)
            _require_scratch(scratch, name)
            yield scratch
        finally:
            _drop(cur, name)


def _require_scratch(settings: Settings, name: str) -> None:
    with db_connect(settings) as conn, conn.cursor() as cur:
        cur.execute("SELECT current_database()")
        if cur.fetchone()[0] != name:
            raise RuntimeError("the restore test did not reach its own database")


def _sample(media: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Some files, at random, so that over time every one gets its turn."""
    picked: list[dict[str, Any]] = []
    left = SAMPLE_BYTES
    for item in secrets.SystemRandom().sample(media, len(media)):
        if len(picked) == SAMPLE_FILES:
            break
        if item["bytes"] <= left or not picked:
            picked.append(item)
            left -= item["bytes"]
    return picked


def _check_media(folder: Any, manifest: dict[str, Any]) -> int:
    """Every file is there with its size, and a sample has the right contents."""
    for item in manifest["media"]:
        path = backup_files.media_file(folder, manifest, item)
        if not backup_files.is_whole(path, item["bytes"]):
            _set_aside(path)
            raise BackupError(f"a media file of the backup is missing or cut off ({item['key']})")
    sample = _sample(manifest["media"])
    for item in sample:
        backup_files.go_on()
        path = backup_files.media_file(folder, manifest, item)
        if not backup_files.is_right(path, item["sha256"]):
            _set_aside(path)
            raise BackupError(f"a media file of the backup is damaged ({item['key']})")
    return len(sample)


def _set_aside(path: Any) -> None:
    """Take a damaged file out of the pool: the next backup copies it from the studio again."""
    if path.parent.parent.name != backup_files.POOL or not path.exists():
        return
    try:
        path.replace(path.with_name(f"{path.name}.damaged"))
    except OSError:
        LOGGER.warning("the damaged file %s could not be set aside", path, exc_info=True)


def run(settings: Settings) -> dict[str, Any]:
    """Test the newest backup. Raises ``BackupError`` with what is wrong with it."""
    backups = studio_backup.list_backups()
    if not backups:
        raise BackupError("there is no backup to test")
    # One with media when there is one: that is what a person would restore.
    chosen = next((b for b in backups if b["with_media"]), backups[0])
    folder = studio_backup.backup_folder() / chosen["name"]
    manifest = studio_backup.read_manifest(folder)
    checked = _check_media(folder, manifest)
    studio_backup.check_files(folder, manifest, media=[])
    database = manifest["database"]
    with scratch_database(settings) as scratch:
        migrations.apply_migrations(scratch, connect=db_connect)
        rows = backup_database.load_database(scratch, folder / "database", database)
        for item in database["tables"]:
            if rows.get(item["table"], item["rows"]) != item["rows"]:
                raise BackupError(
                    f"{rows[item['table']]} of {item['rows']} rows came back in {item['table']}"
                )
        with db_connect(scratch) as conn:
            log = storage_audit.verify_in(conn)
            entry = conn.execute(
                "SELECT detail->>'log_problem' FROM studio_audit ORDER BY seq DESC LIMIT 1"
            ).fetchone()
        problem = (entry[0] if entry else None) or next(iter(log["problems"]), None)
        if problem:
            raise BackupError(f"the activity log in the backup does not hold: {problem}")
    LOGGER.info("backup %s can be restored", chosen["name"])
    return {
        "name": chosen["name"],
        "backup_made_at": chosen["created_at"],
        "tables": len(database["tables"]),
        "rows": sum(item["rows"] for item in database["tables"]),
        "media_files": len(manifest["media"]),
        "media_checked": checked,
    }
