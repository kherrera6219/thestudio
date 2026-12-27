"""studio_storage.py — the media storage policy in action (build-out PR 12b).

``policy()`` reads ``STUDIO_STORAGE_POLICY_JSON`` (size limits per kind in MB,
retention days). Generation and rendering check sizes before storing a file.
``run_cleanup`` previews or performs a production's cleanup: it deletes the
files the policy no longer needs from object storage and marks their asset
rows as purged. It is a preview unless asked otherwise, and nothing runs it on
a timer: deleting media cannot be undone. While the setting has a mistake it only
previews, because the defaults it falls back to may delete too much. Pure rules live in
``studio/storage_policy.py``.
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from typing import Any

from . import storage_audit, studio_render, work_pools
from . import storage_productions as sp
from .studio import storage_policy as rules

LOGGER = logging.getLogger(__name__)

POLICY_ENV = rules.POLICY_ENV


def policy() -> rules.StoragePolicy:
    return rules.load_policy(os.getenv(POLICY_ENV, ""))


def check_size(kind: str, size: int) -> None:
    """Raise ``storage_policy.AssetTooLarge`` when a file is over the configured limit."""
    rules.check_size(policy(), kind, size)


def _used_clips(settings: Any, production_id: str) -> dict[str, str]:
    plan = sp.get_shot_plan(settings, production_id)
    return studio_render._selected_assets(settings, production_id, plan)


def _plan(
    settings: Any, production_id: str, policy: rules.StoragePolicy, now: datetime
) -> tuple[dict[str, Any], rules.CleanupPlan]:
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    assets = sp.list_assets(settings, production_id, limit=None)
    takes = sp.list_production_takes(settings, production_id)
    used = _used_clips(settings, production_id)
    return production, rules.plan_cleanup(production, assets, takes, used, policy, now=now)


async def run_cleanup(
    settings: Any,
    production_id: str,
    *,
    dry_run: bool = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Preview (default) or perform the cleanup of one production's unused media.

    Raises ``storage_policy.PolicyInvalid`` instead of deleting while the settings have a
    mistake; the preview works and lists the problems under ``policy``.
    """
    from . import object_store

    now = now or datetime.now(UTC)
    active = policy()
    if not dry_run:
        rules.require_valid(active)
    production, plan = await asyncio.to_thread(_plan, settings, production_id, active, now)
    report: dict[str, Any] = {
        "production_id": production_id,
        "status": production["status"],
        "dry_run": dry_run,
        "policy": active.to_dict(),
        **plan.to_dict(),
    }
    if dry_run:
        return report
    about = {"title": production["title"], "files": len(plan.purge)}
    await asyncio.to_thread(
        lambda: storage_audit.record(
            settings,
            "cleanup_started",
            production_id=production_id,
            detail={**about, "bytes": report["purge_bytes"]},
        )
    )
    purged: list[str] = []
    errors: list[dict[str, str]] = []
    for item in plan.purge:
        uri = str(item["uri"])
        try:
            if item["delete_object"]:
                key = studio_render._key_of(uri)
                await work_pools.media(object_store.delete_object, settings, key)
            await asyncio.to_thread(
                sp.mark_asset_purged,
                settings,
                production_id,
                str(item["asset_id"]),
                reason=str(item["reason"]),
                purged_at=now.isoformat(),
            )
            purged.append(str(item["asset_id"]))
        except Exception as exc:
            LOGGER.warning("could not purge %s: %s", item["asset_id"], exc)
            errors.append({"asset_id": str(item["asset_id"]), "error": str(exc)[:300]})
    report.update(purged=purged, errors=errors, cleaned_at=now.isoformat())
    await asyncio.to_thread(
        lambda: sp.update_production(
            settings,
            production_id,
            metadata={
                "storage": {
                    k: report[k]
                    for k in ("purged", "errors", "cleaned_at", "purge_bytes", "kept", "waiting")
                }
            },
            decision=sp.Decision(
                "cleanup_finished",
                None,
                {"deleted": len(purged), "failed": len(errors)},
            ),
        )
    )
    return report
