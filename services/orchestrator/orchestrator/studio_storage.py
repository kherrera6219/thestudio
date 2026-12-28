"""studio_storage.py — the media storage policy in action (build-out PR 12b).

``policy()`` reads ``STUDIO_STORAGE_POLICY_JSON`` (size limits per kind in MB,
retention days). Generation and rendering check sizes before storing a file.
``run_cleanup`` previews or performs a production's cleanup: it deletes the
files the policy no longer needs from object storage and marks their asset
rows as purged. It is a preview unless asked otherwise: deleting media cannot be undone.
``finished_films`` lists the same files for every film that was delivered some days ago, and
``clean_finished`` deletes exactly those. The studio does that by itself only when a person
switched it on (``studio_maintenance.py``). While the setting has a mistake it only
previews, because the defaults it falls back to may delete too much. Pure rules live in
``studio/storage_policy.py``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta
from typing import Any

from shared_runtime import config

from . import (
    storage_assets,
    storage_audit,
    storage_jobs,
    storage_shots,
    storage_takes,
    studio_files,
    work_pools,
)
from . import storage_productions as sp
from .studio import storage_policy as rules

LOGGER = logging.getLogger(__name__)

POLICY_ENV = rules.POLICY_ENV


def policy() -> rules.StoragePolicy:
    return rules.load_policy(config.text(POLICY_ENV))


def check_size(kind: str, size: int) -> None:
    """Raise ``storage_policy.AssetTooLarge`` when a file is over the configured limit."""
    rules.check_size(policy(), kind, size)


def _used_clips(settings: Any, production_id: str) -> dict[str, str]:
    plan = storage_shots.get_shot_plan(settings, production_id)
    return storage_takes.selected_assets(settings, production_id, plan)


def _plan(
    settings: Any, production_id: str, policy: rules.StoragePolicy, now: datetime
) -> tuple[dict[str, Any], rules.CleanupPlan]:
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    assets = storage_assets.list_assets(settings, production_id, limit=None)
    takes = storage_takes.list_production_takes(settings, production_id)
    used = _used_clips(settings, production_id)
    return production, rules.plan_cleanup(production, assets, takes, used, policy, now=now)


async def run_cleanup(
    settings: Any,
    production_id: str,
    *,
    dry_run: bool = True,
    now: datetime | None = None,
    only: Collection[str] | None = None,
) -> dict[str, Any]:
    """Preview (default) or perform the cleanup of one production's unused media.

    ``only``: delete nothing but these assets, whatever else the plan finds by now.
    Raises ``storage_policy.PolicyInvalid`` instead of deleting while the settings have a
    mistake; the preview works and lists the problems under ``policy``.
    """
    from . import object_store

    now = now or datetime.now(UTC)
    active = policy()
    if not dry_run:
        rules.require_valid(active)
    production, plan = await asyncio.to_thread(_plan, settings, production_id, active, now)
    if only is not None:
        plan.purge = [item for item in plan.purge if item["asset_id"] in only]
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
    if only is not None:
        about["automatic"] = True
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
                key = studio_files.key_of(uri)
                await work_pools.media(object_store.delete_object, settings, key)
            await asyncio.to_thread(
                storage_assets.mark_asset_purged,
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


# ---------------------------------------------------------------------------
# Films that are finished
# ---------------------------------------------------------------------------


def _delivered_at(production: dict[str, Any]) -> datetime | None:
    """When the finished film was approved; None when its record does not say."""
    approved = [
        review.get("at")
        for review in (production.get("metadata") or {}).get("reviews") or []
        if review.get("decision") == "approve"
    ]
    try:
        return datetime.fromisoformat(str(approved[-1])).astimezone(UTC)
    except IndexError, ValueError:
        return None


def finished_films(
    settings: Any, days: int, *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """The films delivered at least ``days`` ago, each with the files a clean-up deletes.

    This list is what the console shows, and what ``clean_finished`` works from.
    """
    now = now or datetime.now(UTC)
    films = []
    for production_id in sp.production_ids(settings, status="delivered"):
        production = sp.get_production(settings, production_id)
        at = _delivered_at(production) if production else None
        if production is None or at is None or at > now - timedelta(days=days):
            continue
        _production, plan = _plan(settings, production_id, policy(), now)
        if plan.purge:
            films.append(
                {
                    "production_id": production_id,
                    "title": production["title"],
                    "delivered_at": at.isoformat(),
                    "files": [
                        {
                            key: item[key]
                            for key in ("asset_id", "kind", "shot_id", "reason", "bytes")
                        }
                        for item in plan.purge
                    ],
                    "bytes": plan.bytes,
                }
            )
    return sorted(films, key=lambda film: str(film["delivered_at"]))


async def clean_finished(
    settings: Any,
    days: int,
    holding: Callable[[str], AbstractAsyncContextManager[Any]],
) -> dict[str, Any]:
    """Delete what ``finished_films`` lists, film by film; each is held meanwhile.

    A film that is in use is left for the next time. Raises ``PolicyInvalid`` like
    ``run_cleanup``.
    """
    rules.require_valid(policy())
    done = {"films": 0, "deleted": 0, "failed": 0, "bytes": 0}
    for film in await asyncio.to_thread(finished_films, settings, days):
        listed = {file["asset_id"]: file["bytes"] for file in film["files"]}
        try:
            async with holding(film["production_id"]):
                report = await run_cleanup(
                    settings, film["production_id"], dry_run=False, only=listed
                )
        except storage_jobs.JobBusy:
            continue
        done["films"] += 1
        done["deleted"] += len(report["purged"])
        done["failed"] += len(report["errors"])
        done["bytes"] += sum(listed[asset_id] for asset_id in report["purged"])
    return done
