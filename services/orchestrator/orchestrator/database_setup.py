"""The database, made ready for this version: a copy, the migrations, the account's rights."""

from __future__ import annotations

from . import backup_files, database_access, migrations, storage_core, studio_backup
from .settings import Settings


def copy_before_update(settings: Settings, from_version: str, to_version: str) -> None:
    """Keep the database as it is now, so that the update can be undone."""
    try:
        studio_backup.before_update(settings, from_version, to_version)
    except Exception as exc:
        cause = str(exc) if isinstance(exc, backup_files.BackupError) else type(exc).__name__
        raise migrations.MigrationRefused(
            "theStudio did not update its data, because it could not save a copy first: "
            f"{cause}. Nothing was changed. It tries again by itself once this is fixed"
        ) from exc


def ensure_db_schema(settings: Settings) -> None:
    """Apply schema migrations, then set what the studio's own account may do."""
    migrations.apply_migrations(
        settings, connect=storage_core.db_connect, copy_first=copy_before_update
    )
    database_access.apply(settings, connect=storage_core.db_connect)
