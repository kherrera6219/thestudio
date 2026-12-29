"""studio_shoot.py: the shot production engine (build-out PR 6).

A shoot makes the production's reference pictures first (``studio_references.py``), then one
video clip per shot, several at a time (``studio_takes.py``). Every job reserves its cost
before it calls the provider (``studio_jobs.py``). A failed shot retries alone; a refused or
flagged prompt needs a person; a refused reservation stops the shoot.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from typing import Any

from . import (
    job_stop,
    storage_assets,
    storage_shots,
    storage_spend,
    studio_generation,
    studio_references,
    studio_takes,
)
from . import storage_productions as sp
from .studio import activity, progress
from .studio import shoot as plan
from .studio.media_providers import MediaProviderRegistry

LOGGER = logging.getLogger(__name__)

SHOOTABLE_STATUSES = frozenset({"brief_locked", "in_production"})


@activity.step("DP", doing="filming the shots")
async def run_shoot(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    registry: MediaProviderRegistry | None = None,
    max_parallel: int = plan.MAX_PARALLEL,
    max_attempts: int = plan.MAX_ATTEMPTS,
    redo_references: list[str] | None = None,
    film_without: list[str] | None = None,
    use_pictures: list[str] | None = None,
    retry_rejected: bool = False,
) -> dict[str, Any]:
    """Run the shoot to the end, to the cap, or to a decision. Returns the report.

    When a person stops it, the report is kept and ``StopRequested`` goes on to the run.

    ``redo_references`` names references (``character:pip``) to make again first.
    ``film_without`` names references a person chose to film without. The choice is kept
    on the production, so Creative QC's redos follow it, until the reference is redone.
    ``use_pictures`` names pictures (asset ids) that a person picked over the newest version.
    ``retry_rejected`` films the shots that stopped for a person again; only a run a
    person started sets it, so Creative QC's own redos never override a stop.
    """
    production, shot_plan = await _open_shoot(settings, production_id, retry_rejected)
    progress.expect(*progress.SHOT * len(plan.shots_to_generate(shot_plan)))
    registry = registry or studio_generation.registry_for(vault)
    studio_generation.recall_reviews(production, shot_plan)
    report = plan.ShootReport()
    references: dict[str, dict[str, Any]] = {}
    try:
        references = await studio_references.gather_references(
            settings,
            registry,
            production,
            vault,
            shot_plan,
            report,
            max_attempts=max_attempts,
            redo=redo_references,
            film_without=film_without,
            use=use_pictures,
        )
    except job_stop.StopRequested:
        report.stopped = True
    # A reference that is missing, or that the Art Reviewer rejected twice, holds every
    # shot: video is the main cost.
    held = any(d.get("art_review") or d.get("missing") for d in report.decisions)
    if not (report.stop_reason or held or report.stopped):
        takes = studio_takes.TakeRunner(
            settings,
            registry,
            production,
            vault,
            shot_plan,
            references,
            report,
            max_parallel=max_parallel,
            max_attempts=max_attempts,
        )
        await takes.film(plan.shots_to_generate(shot_plan), pilot=plan.nothing_filmed(shot_plan))
    remaining = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    pending = len(plan.shots_to_generate(remaining))
    # A stop that came after the last clip has nothing left to stop here.
    report.stopped = report.stopped or (job_stop.asked() and pending > 0)
    report.status = plan.final_status(report, pending)
    await asyncio.to_thread(
        lambda: sp.update_production(settings, production_id, metadata={"shoot": report.to_dict()})
    )
    if report.stopped:
        raise job_stop.StopRequested
    return report.to_dict()


async def _open_shoot(
    settings: Any, production_id: str, retry_rejected: bool
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The production and its shot plan, once it may be filmed; moves it into production."""
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] not in SHOOTABLE_STATUSES:
        raise sp.pr.ProductionError("the shoot starts after the brief locks")
    # Money held by jobs that died with an earlier process counts, then frees the cap.
    await asyncio.to_thread(
        functools.partial(storage_spend.settle_interrupted, settings, production_id=production_id)
    )
    shot_plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    if not shot_plan:
        raise sp.pr.ProductionError("write the script before the shoot")
    again = plan.rejected_shots(shot_plan) if retry_rejected else []
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    if misshapen := plan.wrong_shape(shot_plan, assets, plan.aspect_ratio(production)):
        LOGGER.info("%s: %d clips have the wrong shape", production_id, len(misshapen))
        again += misshapen
    if again:
        for shot in again:
            await asyncio.to_thread(
                storage_shots.set_shot_status, settings, production_id, str(shot["id"]), "planned"
            )
        shot_plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    if production["status"] == "brief_locked":
        production = await asyncio.to_thread(
            lambda: sp.update_production(settings, production_id, status="in_production")
        )
    return production, shot_plan
