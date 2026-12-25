"""studio_shoot.py — the shot production engine (build-out PR 6).

A shoot generates the production's look-development references first, then
one video clip per shot, several shots at a time. Every job reserves its
expected cost before it calls the provider and settles with the actual cost
after (``storage_spend``), so parallel jobs cannot pass the production's cap
or the studio's monthly cap. A failed shot retries alone; a refused or flagged
prompt needs a person; a refused reservation stops the shoot.

Build-out PR 11: the Director of Photography routes each shot to a video model
by shot type (``studio/routing.py``). With comparison on (the production's
``metadata.compare_models`` or ``STUDIO_COMPARE_TAKES``: ``off``, ``sample`` or
``all``) a shot also gets a take from a second model; Creative QC picks the
winner. A shot that already has a winner is redone on the winning model.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import logging
import os
from typing import Any, Final

from . import storage_productions as sp
from . import storage_spend, studio_art, studio_generation
from .studio import activity, art, bible, routing
from .studio import shoot as plan
from .studio.direction import directed_brief
from .studio.media_providers import (
    MediaKind,
    MediaProviderRegistry,
    MediaRequest,
    ProviderCharged,
    ProviderError,
)
from .studio.roster import STUDIO_ROSTER_BY_ID

LOGGER = logging.getLogger(__name__)

SHOOTABLE_STATUSES = frozenset({"brief_locked", "in_production"})
ROUTES_ENV: Final[str] = "STUDIO_VIDEO_ROUTES"
COMPARE_ENV: Final[str] = "STUDIO_COMPARE_TAKES"
# The role that owns each kind of generated asset; clips go to the shot's specialist.
ROLE_OWNERS: Final[dict[str, str]] = {
    plan.CHARACTER_REF_ROLE: "CHARACTER_DESIGNER",
    plan.LOCATION_REF_ROLE: "ENVIRONMENT_DESIGNER",
    "storyboard": "STORYBOARD",
    "thumbnail": "PACKAGER",
    "narration": "VOICE",
    "sfx": "SOUND_EFFECTS",
    "music": "COMPOSER",
}


def comparison_mode(production: dict[str, Any]) -> str:
    """The production's own setting first, then the studio default."""
    own = (production.get("metadata") or {}).get("compare_models")
    return routing.compare_mode(own if own else os.getenv(COMPARE_ENV, ""))


def route_for_shot(
    shot: dict[str, Any],
    available: list[str],
    *,
    routes: dict[str, str],
    compare: bool,
) -> routing.ShotRoute:
    """Route a shot; a shot whose models were already compared stays on the winner."""
    earlier = (shot.get("metadata") or {}).get("model_comparison") or {}
    winner = str(earlier.get("winner_provider") or "")
    if winner in available:
        base = routing.route_shot(shot, available, routes=routes)
        return routing.ShotRoute(
            shot_id=base.shot_id,
            specialist_id=base.specialist_id,
            provider=winner,
            alternate="",
            shot_type=base.shot_type,
            reason=f"{winner} won this shot's comparison",
        )
    return routing.route_shot(shot, available, routes=routes, compare=compare)


class StorageUnavailable(RuntimeError):
    """Object storage refused the generated file."""


async def run_job(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    media: MediaRequest,
    vault: dict[str, str],
    *,
    role: str,
    shot_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    owner: str = "",
) -> dict[str, Any]:
    """One generation job, recorded as the work of the role that owns it."""
    with (
        activity.for_production(production_id),
        activity.working(owner or ROLE_OWNERS.get(role, ""), "LINE_PRODUCER"),
    ):
        return await _run_job(
            settings,
            registry,
            production_id,
            media,
            vault,
            role=role,
            shot_id=shot_id,
            metadata=metadata,
        )


async def _run_job(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    media: MediaRequest,
    vault: dict[str, str],
    *,
    role: str,
    shot_id: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    """Reserve, generate, store and record one asset.

    The reservation is released only when nothing was bought: a rights block,
    a refusal, or a provider error before the provider took the job. Once the
    provider has billed (a result came back, or a job it accepted was lost),
    the cost settles against the caps even when storing or recording fails.
    """
    estimate = registry.estimate(media)
    reservation = await asyncio.to_thread(
        storage_spend.reserve, settings, production_id, estimate, purpose=role
    )
    rid = reservation["reservation_id"]
    paid: float | None = None
    try:
        try:
            generation = await studio_generation.with_vault(
                vault, lambda: studio_generation.generate(registry, media)
            )
        except ProviderCharged as exc:
            paid = exc.cost_usd
            raise
        result = generation.result
        paid = float(result.cost_usd or 0)
        try:
            stored = await asyncio.to_thread(
                studio_generation.store, settings, production_id, result
            )
        except RuntimeError as exc:
            raise StorageUnavailable(str(exc)) from exc
        return await asyncio.to_thread(
            lambda: sp.record_asset(
                settings,
                production_id,
                kind=result.kind.value,
                uri=stored["uri"],
                role=role,
                shot_plan_id=shot_id,
                content_digest=stored["digest"],
                mime_type=result.mime_type or None,
                duration_s=result.duration_s,
                provider=result.provider,
                model=result.model,
                cost_usd=result.cost_usd,
                metadata={
                    **studio_generation.asset_metadata(generation),
                    "bytes": int(stored.get("bytes") or 0),
                    **(metadata or {}),
                },
                reservation_id=rid,
            )
        )
    except BaseException as exc:
        if paid is None:
            await asyncio.to_thread(storage_spend.release, settings, rid)
        else:
            note = type(exc).__name__
            try:
                await asyncio.to_thread(
                    functools.partial(
                        storage_spend.settle_without_asset,
                        settings,
                        production_id,
                        rid,
                        paid,
                        note=note,
                    )
                )
            except Exception:
                LOGGER.warning("could not settle paid job %s", rid, exc_info=True)
        raise


def _existing_references(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for asset in assets:
        subject = (asset.get("metadata") or {}).get("subject")
        if asset.get("role") in plan.REFERENCE_ROLES and subject and not art.is_replaced(asset):
            found.setdefault(str(subject), asset)
    return found


def _series_references(settings: Any, brief: Any, production_id: str) -> list[dict[str, Any]]:
    """Approved references from earlier episodes of the brief's series, newest first."""
    if not brief.series:
        return []
    return sp.list_reference_assets(
        settings, series=brief.series, exclude_production_id=production_id
    )


def _reuse_reference(
    settings: Any,
    production_id: str,
    brief: Any,
    job: plan.ReferenceJob,
    earlier: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Record an earlier episode's reference for ``job`` instead of generating a new one.

    The new row points at the same stored image and costs nothing, so a
    recurring character keeps one face across the series.
    """
    if not earlier:
        return None
    descriptions = {c.name.strip().lower(): c.description for c in brief.characters}
    description = descriptions.get(job.name.strip().lower(), "") or job.name
    match = bible.recurring_match(job.subject, description, earlier)
    if match is None:
        return None
    meta = dict(match.get("metadata") or {})
    meta.pop("reused_from", None)
    return sp.record_asset(
        settings,
        production_id,
        kind="image",
        uri=str(match["uri"]),
        role=job.role,
        content_digest=match.get("content_digest"),
        mime_type=match.get("mime_type"),
        provider=match.get("provider"),
        model=match.get("model"),
        cost_usd=0.0,
        metadata={
            **meta,
            "subject": job.subject,
            "reused_from": {
                "production_id": match.get("production_id"),
                "asset_id": match.get("asset_id"),
                "subject": (match.get("metadata") or {}).get("subject"),
            },
        },
    )


def _reference_images(settings: Any, assets: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Load stored reference images for a shot as inline image parts."""
    return [image for _asset, image in _loaded_references(settings, assets)]


def _loaded_references(
    settings: Any, assets: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, str]]]:
    """Each reference that could be loaded, with its image; the others are left out."""
    from . import object_store

    images: list[tuple[dict[str, Any], dict[str, str]]] = []
    for asset in assets:
        uri = str(asset.get("uri") or "")
        if not uri.startswith("s3://"):
            continue
        key = uri.split("/", 3)[3] if uri.count("/") >= 3 else ""
        try:
            data = object_store.get_object(settings, key) if key else None
        except Exception:
            LOGGER.warning("could not load reference %s", uri, exc_info=True)
            data = None
        if data:
            images.append(
                (
                    asset,
                    {
                        "bytesBase64Encoded": base64.b64encode(data).decode("ascii"),
                        "mimeType": str(asset.get("mime_type") or "image/png"),
                        "subject": str((asset.get("metadata") or {}).get("subject") or ""),
                    },
                )
            )
    return images


def _picture_gone(settings: Any, asset: dict[str, Any]) -> bool:
    """Whether storage answers that the picture isn't there, rather than not answering."""
    from . import object_store

    uri = str(asset["uri"])
    key = uri.split("/", 3)[3] if uri.count("/") >= 3 else ""
    try:
        return not (key and object_store.get_object(settings, key))
    except Exception:
        LOGGER.warning("object storage did not answer for %s", uri, exc_info=True)
        return False


def _unloaded(
    assets: list[dict[str, Any]], loaded: list[tuple[dict[str, Any], dict[str, str]]]
) -> list[dict[str, Any]]:
    """Stored references that did not load. Dry-run placeholders have nothing to load."""
    have = {asset["asset_id"] for asset, _image in loaded}
    return [
        a
        for a in assets
        if str(a.get("uri") or "").startswith("s3://") and a["asset_id"] not in have
    ]


def _aspect(production: dict[str, Any]) -> str:
    platforms = (production.get("brief") or {}).get("platforms") or []
    vertical = {"tiktok", "youtube_shorts", "instagram_reels", "facebook_reels"}
    return "9:16" if any(p in vertical for p in platforms) else "16:9"


async def _make_reference(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    vault: dict[str, str],
    job: plan.ReferenceJob,
    brief: Any,
    report: plan.ShootReport,
) -> dict[str, Any]:
    """Generate one reference and have the Art Reviewer pass it, with one redo.

    A second rejection becomes a decision: the reference is kept, but no video is
    generated until a person continues with it or asks for a new one.
    """
    prompt = job.prompt
    rejected: dict[str, Any] | None = None
    for attempt in range(2):
        try:
            asset = await run_job(
                settings,
                registry,
                production_id,
                MediaRequest(kind=MediaKind.IMAGE, prompt=prompt, aspect_ratio="16:9"),
                vault,
                role=job.role,
                metadata={"subject": job.subject},
            )
        except Exception:
            if rejected is None:
                raise
            # The redo could not be made. The rejected version stays, for a person to judge.
            LOGGER.warning("could not remake reference %s", job.subject, exc_info=True)
            asset = rejected
            break
        report.references_made += 1
        report.spent_usd += float(asset.get("cost_usd") or 0)
        if rejected is not None:
            await studio_art.mark(
                settings,
                production_id,
                rejected,
                {**rejected["metadata"]["art_review"], "verdict": art.REPLACED},
            )
        review = await studio_generation.with_vault(
            vault,
            functools.partial(
                studio_art.review_reference, settings, production_id, job, asset, brief
            ),
        )
        if review["verdict"] != art.REJECT:
            return asset
        rejected = asset
        if attempt == 0:
            report.references_redone += 1
            prompt = art.redo_prompt(job, review)
    report.decisions.append(
        {
            "reference": job.subject,
            "asset_id": asset["asset_id"],
            "art_review": True,
            "reason": f"the Art Reviewer rejected the {job.subject_kind} reference for {job.name}",
            "issues": asset["metadata"]["art_review"]["issues"],
        }
    )
    return asset


def _reference_missing(
    report: plan.ShootReport, subject: str, reason: str, *, remake: bool = False
) -> None:
    """Ask a person about a reference there is no picture for. No shot is filmed until then.

    ``remake`` marks one that carrying on can't bring back: it has to be made again.
    """
    if any(d.get("missing") and d.get("reference") == subject for d in report.decisions):
        return
    report.decisions.append(
        {"reference": subject, "missing": True, "remake": remake, "reason": reason[:300]}
    )


async def _reference_or_none(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    vault: dict[str, str],
    job: plan.ReferenceJob,
    brief: Any,
    report: plan.ShootReport,
    max_attempts: int,
) -> dict[str, Any] | None:
    """Make one reference, trying again after a provider error, or leave a decision."""
    reason = ""
    for attempt in range(1, max_attempts + 1):
        try:
            return await _make_reference(
                settings, registry, production_id, vault, job, brief, report
            )
        except (studio_generation.GenerationBlocked, studio_generation.GenerationEscalated) as exc:
            reason = str(exc)
            break  # the same prompt would be refused again
        except (ProviderError, StorageUnavailable) as exc:
            reason = str(exc)
            report.failures.append(
                {"reference": job.subject, "attempt": attempt, "error": reason[:300]}
            )
            if isinstance(exc, (StorageUnavailable, ProviderCharged)):
                break  # it was paid for and is lost: a person decides about paying again
    _reference_missing(report, job.subject, reason)
    return None


async def _filmed_without(
    settings: Any,
    production: dict[str, Any],
    film_without: list[str] | None,
    redo_references: list[str] | None,
) -> set[str]:
    """The references a person chose to film without, with this run's answers added."""
    kept = set((production.get("metadata") or {}).get(plan.FILMED_WITHOUT) or [])
    now = (kept | set(film_without or [])) - set(redo_references or [])
    if now != kept:
        await asyncio.to_thread(
            lambda: sp.update_production(
                settings,
                production["production_id"],
                metadata={plan.FILMED_WITHOUT: sorted(now)},
            )
        )
    return now


async def _retire_references(
    settings: Any,
    production_id: str,
    assets: list[dict[str, Any]],
    subjects: set[str],
) -> None:
    """Set aside the current references of ``subjects`` so new ones are made."""
    for asset in assets:
        meta = asset.get("metadata") or {}
        if (
            asset.get("role") in plan.REFERENCE_ROLES
            and meta.get("subject") in subjects
            and not art.is_replaced(asset)
        ):
            review = {**(meta.get("art_review") or {}), "verdict": art.REPLACED}
            await studio_art.mark(settings, production_id, asset, review)


@activity.step("DP")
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
    retry_rejected: bool = False,
) -> dict[str, Any]:
    """Run the shoot to the end, to the cap, or to a decision. Returns the report.

    ``redo_references`` names references (``character:pip``) to make again first.
    ``film_without`` names references a person chose to film without. The choice is kept
    on the production, so Creative QC's redos follow it, until the reference is redone.
    ``retry_rejected`` films the shots that stopped for a person again; only a run a
    person started sets it, so Creative QC's own redos never override a stop.
    """
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] not in SHOOTABLE_STATUSES:
        raise sp.pr.ProductionError("the shoot starts after the brief locks")
    # Money held by jobs that died with an earlier process counts, then frees the cap.
    await asyncio.to_thread(
        functools.partial(storage_spend.settle_interrupted, settings, production_id=production_id)
    )
    shot_plan = await asyncio.to_thread(sp.get_shot_plan, settings, production_id)
    if not shot_plan:
        raise sp.pr.ProductionError("write the script before the shoot")
    if retry_rejected and (rejected := plan.rejected_shots(shot_plan)):
        for shot in rejected:
            await asyncio.to_thread(
                sp.set_shot_status, settings, production_id, str(shot["id"]), "planned"
            )
        shot_plan = await asyncio.to_thread(sp.get_shot_plan, settings, production_id)
    if production["status"] == "brief_locked":
        production = await asyncio.to_thread(
            lambda: sp.update_production(settings, production_id, status="in_production")
        )
    registry = registry or studio_generation.registry_for(vault)
    brief = directed_brief(production)
    aspect = _aspect(production)
    report = plan.ShootReport()
    stop = asyncio.Event()

    # 1. References, one at a time: there are few and every shot depends on them.
    assets = await asyncio.to_thread(
        functools.partial(sp.list_assets, settings, production_id, kind="image", limit=None)
    )
    if redo_references:
        await _retire_references(settings, production_id, assets, set(redo_references))
    without = await _filmed_without(settings, production, film_without, redo_references)
    references = {
        subject: asset
        for subject, asset in _existing_references(assets).items()
        if subject not in without
    }
    wanted = [job for job in plan.reference_jobs(brief, shot_plan) if job.subject not in without]
    jobs = [job for job in wanted if job.subject not in references]
    report.references_existing += len(wanted) - len(jobs)
    earlier = (
        await asyncio.to_thread(_series_references, settings, brief, production_id) if jobs else []
    )
    remade = {
        *(redo_references or []),
        *((production.get("metadata") or {}).get("look_changes") or {}),
    }
    for job in jobs:
        # A reference the user asked to make again is never replaced by an older copy.
        candidates = [] if job.subject in remade else earlier
        with activity.working("ARCHIVIST" if candidates else ""):
            reused = await asyncio.to_thread(
                _reuse_reference, settings, production_id, brief, job, candidates
            )
        if reused is not None:
            references[job.subject] = reused
            report.references_reused += 1
            continue
        try:
            asset = await _reference_or_none(
                settings, registry, production_id, vault, job, brief, report, max_attempts
            )
        except storage_spend.SpendRefused as exc:
            report.stop_reason = str(exc)
            break
        if asset is not None:
            references[job.subject] = asset

    # 2. Shots, several at a time; each retries alone. The DP routes each one.
    # A reference that is missing, or that the Art Reviewer rejected twice, holds every
    # shot: video is the main cost.
    held = any(d.get("art_review") or d.get("missing") for d in report.decisions)
    pending = [] if report.stop_reason or held else plan.shots_to_generate(shot_plan)
    gate = asyncio.Semaphore(max(1, max_parallel))
    available = registry.provider_names(MediaKind.VIDEO)
    routes = routing.parse_routes(os.getenv(ROUTES_ENV, ""))
    mode = comparison_mode(production)
    first_in_scene = {
        str(scene_shots[0]["id"])
        for scene in shot_plan
        if (scene_shots := scene.get("shots") or [])
    }

    async def take_on(
        shot_id: str,
        media: MediaRequest,
        route: routing.ShotRoute,
        provider: str,
        refs: list[dict[str, Any]],
        prompt: str,
        *,
        alternate: bool = False,
    ) -> str:
        """Run one model's attempts for a shot: ok, stop, decision or failed."""
        model = registry.provider_for(MediaKind.VIDEO, provider).model
        request = MediaRequest(
            kind=media.kind,
            prompt=media.prompt,
            duration_s=media.duration_s,
            aspect_ratio=media.aspect_ratio,
            style=media.style,
            options=media.options,
            provider=provider,
        )
        for attempt in range(1, max_attempts + 1):
            take = await asyncio.to_thread(
                functools.partial(
                    sp.record_take,
                    settings,
                    production_id,
                    shot_id,
                    status="running",
                    prompt=prompt,
                    provider=provider,
                    model=model,
                    metadata={
                        "attempt": attempt,
                        "references": [r.get("asset_id") for r in refs],
                        "specialist": route.specialist_id,
                        "compared": bool(route.alternate),
                    },
                )
            )
            report.takes += 1
            try:
                asset = await run_job(
                    settings,
                    registry,
                    production_id,
                    request,
                    vault,
                    role="clip",
                    shot_id=shot_id,
                    metadata={"take_id": take["take_id"]},
                    owner=STUDIO_ROSTER_BY_ID[route.specialist_id].short_code,
                )
            except storage_spend.SpendRefused as exc:
                await _fail_take(settings, production_id, take, f"stopped at cap: {exc}")
                report.stop_reason = str(exc)
                stop.set()
                return "stop"
            except (
                studio_generation.GenerationBlocked,
                studio_generation.GenerationEscalated,
            ) as exc:
                await _fail_take(settings, production_id, take, str(exc))
                if alternate:
                    # The shot still has its main take; a refusing alternate is just a loss.
                    report.failures.append(
                        {
                            "shot_id": shot_id,
                            "provider": provider,
                            "attempt": attempt,
                            "error": f"alternate refused: {exc}"[:300],
                        }
                    )
                    return "failed"
                report.decisions.append({"shot_id": shot_id, "reason": str(exc)})
                return "decision"
            except (ProviderError, StorageUnavailable) as exc:
                await _fail_take(settings, production_id, take, str(exc)[:500])
                report.failures.append(
                    {
                        "shot_id": shot_id,
                        "provider": provider,
                        "attempt": attempt,
                        "error": str(exc)[:300],
                    }
                )
                if isinstance(exc, StorageUnavailable):
                    # The clip was paid for and could not be kept; so would the next one be.
                    stop.set()
                    return "failed"
                if isinstance(exc, ProviderCharged):
                    # Another try could buy the same clip twice, so a person decides.
                    if alternate:
                        return "failed"
                    report.decisions.append(
                        {
                            "shot_id": shot_id,
                            "reason": f"{provider} may have charged for this shot, but no clip "
                            f"came back ({str(exc)[:200]}). Carrying on films it again.",
                        }
                    )
                    return "decision"
                continue
            except Exception as exc:
                await _fail_take(settings, production_id, take, type(exc).__name__)
                raise
            await asyncio.to_thread(
                functools.partial(
                    sp.update_take,
                    settings,
                    production_id,
                    take["take_id"],
                    status="succeeded",
                    asset_id=asset["asset_id"],
                )
            )
            report.spent_usd += float(asset.get("cost_usd") or 0)
            report.takes_by_provider[provider] = report.takes_by_provider.get(provider, 0) + 1
            return "ok"
        return "failed"

    async def shoot_one(shot: dict[str, Any]) -> None:
        async with gate:
            if stop.is_set():
                report.shots_skipped += 1
                return
            shot_id = str(shot["id"])
            route = route_for_shot(
                shot,
                available,
                routes=routes,
                compare=routing.wants_comparison(mode, first_in_scene=shot_id in first_in_scene),
            )
            prompt = plan.shot_prompt(shot, brief)
            refs = plan.shot_references(shot, references)
            options: dict[str, Any] = {}
            loaded = await asyncio.to_thread(_loaded_references, settings, refs)
            if lost := _unloaded(refs, loaded):
                # Filming now would pay for a clip without the look it was planned with.
                stop.set()
                for asset in lost:
                    gone = await asyncio.to_thread(_picture_gone, settings, asset)
                    _reference_missing(
                        report,
                        str((asset.get("metadata") or {}).get("subject") or ""),
                        "its stored picture is gone" if gone else "its picture could not be loaded",
                        remake=gone,
                    )
                return
            if loaded:
                options["reference_images"] = [image for _asset, image in loaded]
            media = MediaRequest(
                kind=MediaKind.VIDEO,
                prompt=prompt,
                duration_s=float(shot["duration_s"]),
                aspect_ratio=aspect,
                style=str(shot.get("style") or ""),
                options=options,
            )
            await asyncio.to_thread(
                sp.merge_shot_metadata,
                settings,
                production_id,
                shot_id,
                {"route": route.to_dict()},
            )
            await asyncio.to_thread(
                sp.set_shot_status, settings, production_id, shot_id, "generating"
            )
            outcomes = [await take_on(shot_id, media, route, route.provider, refs, prompt)]
            second = route.alternate
            if outcomes[0] == "failed" and not second:
                # The routed model failed every attempt: fall back to another model.
                second = next((name for name in available if name != route.provider), "")
            if second and outcomes[0] in {"ok", "failed"} and not stop.is_set():
                outcomes.append(
                    await take_on(
                        shot_id,
                        media,
                        route,
                        second,
                        refs,
                        prompt,
                        alternate=True,
                    )
                )
            if "ok" in outcomes:
                await asyncio.to_thread(
                    sp.set_shot_status, settings, production_id, shot_id, "generated"
                )
                report.shots_generated += 1
                if route.alternate and outcomes.count("ok") > 1:
                    report.shots_compared += 1
                return
            status = "rejected" if "decision" in outcomes else "planned"
            await asyncio.to_thread(sp.set_shot_status, settings, production_id, shot_id, status)

    async def shoot_guarded(shot: dict[str, Any]) -> None:
        """An unexpected error ends one shot and stops the shoot; running clips finish.

        Without this, one error would end the run while the other shots kept generating
        (and spending) with nothing holding the production.
        """
        try:
            await shoot_one(shot)
        except Exception as exc:
            LOGGER.exception("shot %s stopped the shoot", shot["id"])
            stop.set()
            report.failures.append(
                {"shot_id": str(shot["id"]), "error": f"{type(exc).__name__}: {exc}"[:300]}
            )

    await asyncio.gather(*(shoot_guarded(shot) for shot in pending))
    remaining = await asyncio.to_thread(sp.get_shot_plan, settings, production_id)
    report.status = plan.final_status(report, len(plan.shots_to_generate(remaining)))
    await asyncio.to_thread(
        lambda: sp.update_production(settings, production_id, metadata={"shoot": report.to_dict()})
    )
    return report.to_dict()


async def _fail_take(settings: Any, production_id: str, take: dict[str, Any], note: str) -> None:
    await asyncio.to_thread(
        lambda: sp.update_take(
            settings, production_id, take["take_id"], status="failed", review_notes=note
        )
    )
