"""studio_references.py: the look-development pictures that every shot is filmed from.

Each character and location gets one reference picture. The Art Reviewer passes it, an
earlier episode of the series can lend it, and a person decides when there is none.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import logging
from collections.abc import Mapping
from typing import Any

from . import (
    job_stop,
    object_store,
    storage_assets,
    storage_spend,
    studio_art,
    studio_files,
    studio_generation,
    studio_jobs,
)
from . import storage_productions as sp
from .studio import activity, art, bible, progress
from .studio import shoot as plan
from .studio.direction import directed_brief
from .studio.media_providers import (
    MediaKind,
    MediaProviderRegistry,
    MediaRequest,
    ProviderCharged,
    ProviderError,
    ProviderRejected,
)

LOGGER = logging.getLogger(__name__)


def existing_references(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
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
    return storage_assets.list_reference_assets(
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
    try:
        return record_reuse(settings, production_id, job, match, meta)
    except studio_files.FileGone:
        # The other production was deleted since the list was read: make a new picture.
        return None


def record_reuse(
    settings: Any,
    production_id: str,
    job: plan.ReferenceJob,
    match: Mapping[str, Any],
    meta: dict[str, Any],
) -> dict[str, Any]:
    return storage_assets.record_asset(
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


def reference_images(settings: Any, assets: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Load stored reference images for a shot as inline image parts."""
    return [image for _asset, image in loaded_references(settings, assets)]


def loaded_references(
    settings: Any, assets: list[dict[str, Any]]
) -> list[tuple[dict[str, Any], dict[str, str]]]:
    """Each reference that could be loaded, with its image; the others are left out."""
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


def picture_gone(settings: Any, asset: dict[str, Any]) -> bool:
    """Whether storage answers that the picture isn't there, rather than not answering."""
    uri = str(asset["uri"])
    key = uri.split("/", 3)[3] if uri.count("/") >= 3 else ""
    try:
        return not (key and object_store.get_object(settings, key))
    except Exception:
        LOGGER.warning("object storage did not answer for %s", uri, exc_info=True)
        return False


def unloaded(
    assets: list[dict[str, Any]], loaded: list[tuple[dict[str, Any], dict[str, str]]]
) -> list[dict[str, Any]]:
    """Stored references that did not load. Dry-run placeholders have nothing to load."""
    have = {asset["asset_id"] for asset, _image in loaded}
    return [
        a
        for a in assets
        if str(a.get("uri") or "").startswith("s3://") and a["asset_id"] not in have
    ]


async def _in_the_look(
    settings: Any, production_id: str, prompt: str, rejected: dict[str, Any] | None = None
) -> MediaRequest:
    """The order for one picture, with the person's own sample of the look when there is one.

    A picture that is made again starts from the ``rejected`` one, so what was right stays.
    """
    images = await asyncio.to_thread(
        lambda: storage_assets.list_assets(settings, production_id, kind="image", limit=None)
    )
    sample = next(
        (a for a in images if a.get("role") == plan.STYLE_REF_ROLE and not art.is_replaced(a)),
        None,
    )
    pictures = await asyncio.to_thread(reference_images, settings, [sample]) if sample else []
    if pictures:
        prompt += " The attached picture shows only the look to follow; copy nothing that is in it."
    before = await asyncio.to_thread(reference_images, settings, [rejected]) if rejected else []
    if before:
        prompt += (
            f" The {'last' if pictures else 'attached'} picture is the version that was turned "
            "down: change only what is wrong in it and keep the rest."
        )
        pictures = [*pictures, *before]
    return MediaRequest(
        kind=MediaKind.IMAGE,
        prompt=prompt,
        aspect_ratio="16:9",
        options={"reference_images": pictures} if pictures else {},
    )


async def _reference_picture(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    vault: dict[str, str],
    job: plan.ReferenceJob,
    prompt: str,
    rejected: dict[str, Any] | None,
) -> dict[str, Any]:
    """Generate one picture. ``rejected`` is the version it replaces: if the redo can't be
    made, that one stays, for a person to judge."""
    try:
        return await studio_jobs.run_job(
            settings,
            registry,
            production_id,
            await _in_the_look(settings, production_id, prompt, rejected),
            vault,
            role=job.role,
            metadata={"subject": job.subject},
        )
    except job_stop.StopRequested, asyncio.CancelledError:
        if rejected is not None:
            review = {**rejected["metadata"]["art_review"], art.REDO: True}
            await studio_art.mark(settings, production_id, rejected, review)
        raise
    except Exception:
        if rejected is None:
            raise
        LOGGER.warning("could not remake reference %s", job.subject, exc_info=True)
        return rejected


async def _make_reference(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    vault: dict[str, str],
    job: plan.ReferenceJob,
    brief: Any,
    report: plan.ShootReport,
    begun: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate one reference and have the Art Reviewer pass it, with one redo.

    A second rejection becomes a decision: the reference is kept, but no video is
    generated until a person continues with it or asks for a new one. ``begun`` is a
    picture whose review or redo was stopped (``art.unfinished``): it is not made again.
    """
    prompt = job.prompt
    rejected: dict[str, Any] | None = None
    first: dict[str, Any] | None = None
    attempts = [0, 1]
    if begun is not None and (review := begun["metadata"]["art_review"]).pop(art.REDO, False):
        await studio_art.mark(settings, production_id, begun, review)
        rejected, begun, attempts = begun, None, [1]
        prompt = art.redo_prompt(job, review)
    for attempt in attempts:
        if begun is not None:
            asset, begun = begun, None
        else:
            asset = await _reference_picture(
                settings, registry, production_id, vault, job, prompt, rejected
            )
            if asset is rejected:
                break
            report.references_made += 1
            report.spent_usd += float(asset.get("cost_usd") or 0)
        if rejected is not None:
            first = rejected
            await studio_art.mark(
                settings,
                production_id,
                rejected,
                {**rejected["metadata"]["art_review"], "verdict": art.REPLACED},
            )
        try:
            review = await studio_generation.with_vault(
                vault,
                functools.partial(
                    studio_art.review_reference, settings, production_id, job, asset, brief
                ),
            )
        except job_stop.StopRequested, asyncio.CancelledError:
            await studio_art.mark(settings, production_id, asset, {"verdict": art.PENDING})
            raise
        if review["verdict"] != art.REJECT:
            return asset
        rejected = asset
        if attempt == 0:
            report.references_redone += 1
            progress.expect(progress.PICTURE, progress.ART)
            prompt = art.redo_prompt(job, review)
    report.decisions.append(
        {
            "reference": job.subject,
            "asset_id": asset["asset_id"],
            "art_review": True,
            "reason": f"the Art Reviewer rejected the {job.subject_kind} reference for {job.name}",
            "issues": asset["metadata"]["art_review"]["issues"],
            # The redo is not always the better one, so a person can still pick the first.
            "earlier": first
            and {
                "asset_id": first["asset_id"],
                "issues": first["metadata"]["art_review"]["issues"],
            },
        }
    )
    return asset


def reference_missing(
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


# Pictures made side by side: making and reviewing one takes minutes.
_AT_ONCE = 3

# A lost picture was paid for, so a person decides about paying again; an order that the
# provider does not accept gets the same answer again.
_NO_SECOND_TRY = (studio_jobs.StorageUnavailable, ProviderCharged, ProviderRejected)


async def _reference_or_none(
    settings: Any,
    registry: MediaProviderRegistry,
    production_id: str,
    vault: dict[str, str],
    job: plan.ReferenceJob,
    brief: Any,
    report: plan.ShootReport,
    max_attempts: int,
    begun: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Make one reference, trying again after a provider error, or leave a decision."""
    reason = ""
    for attempt in range(1, max_attempts + 1):
        try:
            return await _make_reference(
                settings, registry, production_id, vault, job, brief, report, begun
            )
        except (studio_generation.GenerationBlocked, studio_generation.GenerationEscalated) as exc:
            reason = str(exc)
            break  # the same prompt would be refused again
        except (ProviderError, studio_jobs.StorageUnavailable) as exc:
            reason = str(exc)
            report.failures.append(
                {"reference": job.subject, "attempt": attempt, "error": reason[:300]}
            )
            if isinstance(exc, _NO_SECOND_TRY):
                break
    reference_missing(report, job.subject, reason)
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
    changing: frozenset[str] = frozenset(),
) -> None:
    """Set aside the current references of ``subjects`` so new ones are made.

    One of ``changing`` that the Art Reviewer turned down stays until its redo, which starts
    from it and is told its faults (``_make_reference``).
    """
    for asset in assets:
        meta = asset.get("metadata") or {}
        if (
            asset.get("role") in plan.REFERENCE_ROLES
            and meta.get("subject") in subjects
            and not art.is_replaced(asset)
        ):
            review = meta.get("art_review") or {}
            if meta["subject"] in changing and review.get("verdict") == art.REJECT:
                patch: dict[str, Any] = {art.REDO: True}
            else:
                patch = {"verdict": art.REPLACED}
            await studio_art.mark(settings, production_id, asset, {**review, **patch})


async def _use_pictures(
    settings: Any, production_id: str, assets: list[dict[str, Any]], chosen: set[str]
) -> None:
    """Take the versions a person picked, and set the other ones of the same subjects aside.

    A picked picture keeps what the Art Reviewer said about it. Ids that are not pictures of
    this production are refused: nothing may be filmed with another picture than was meant.
    """
    picked = {
        str((asset.get("metadata") or {}).get("subject")): asset
        for asset in assets
        if asset["asset_id"] in chosen and asset.get("role") in plan.REFERENCE_ROLES
    }
    if len(picked) != len(chosen):
        raise sp.pr.ProductionError("a chosen picture is not a reference of this production")
    others = [asset for asset in assets if asset["asset_id"] not in chosen]
    await _retire_references(settings, production_id, others, set(picked))
    for asset in picked.values():
        review = {**((asset.get("metadata") or {}).get("art_review") or {})}
        if review.get("verdict") == art.REPLACED:
            await studio_art.mark(
                settings, production_id, asset, {**review, "verdict": art.REJECT, "picked": True}
            )


async def gather_references(
    settings: Any,
    registry: MediaProviderRegistry,
    production: dict[str, Any],
    vault: dict[str, str],
    shot_plan: list[dict[str, Any]],
    report: plan.ShootReport,
    *,
    max_attempts: int,
    redo: list[str] | None = None,
    film_without: list[str] | None = None,
    use: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """The picture for every subject of the film: kept, taken from an earlier episode or made.

    A few are made at once. A refused reservation begins no more of them and becomes the
    report's ``stop_reason``.
    """
    production_id = production["production_id"]
    brief = directed_brief(production)
    assets = await asyncio.to_thread(
        functools.partial(
            storage_assets.list_assets, settings, production_id, kind="image", limit=None
        )
    )
    if use:
        await _use_pictures(settings, production_id, assets, set(use))
    look_changes = {*((production.get("metadata") or {}).get("look_changes") or {})}
    if redo:
        changing = frozenset(set(redo) - look_changes)
        await _retire_references(settings, production_id, assets, set(redo), changing)
    without = await _filmed_without(settings, production, film_without, redo)
    references = {
        subject: asset
        for subject, asset in existing_references(assets).items()
        if subject not in without
    }
    wanted = [job for job in plan.reference_jobs(brief, shot_plan) if job.subject not in without]
    to_film = bool(plan.shots_to_generate(shot_plan))
    begun = {
        name: references.pop(name)
        for name in [*references]
        if art.unfinished(references[name]) or (to_film and art.unseen(references[name]))
    }
    jobs = [job for job in wanted if job.subject not in references]
    report.references_existing += len(wanted) - len(jobs)
    progress.expect(*(progress.PICTURE, progress.ART) * len(jobs))
    earlier = (
        await asyncio.to_thread(_series_references, settings, brief, production_id) if jobs else []
    )
    remade = {*(redo or []), *look_changes}
    to_make: list[plan.ReferenceJob] = []
    for job in jobs:
        # A reference the user asked to make again is never replaced by an older copy.
        candidates = [] if job.subject in remade or job.subject in begun else earlier
        with activity.working("ARCHIVIST" if candidates else ""):
            reused = await asyncio.to_thread(
                _reuse_reference, settings, production_id, brief, job, candidates
            )
        if reused is not None:
            references[job.subject] = reused
            report.references_reused += 1
        else:
            to_make.append(job)
    seats = asyncio.Semaphore(_AT_ONCE)

    async def make(job: plan.ReferenceJob) -> dict[str, Any] | None:
        async with seats:
            if report.stop_reason:
                return None
            try:
                return await _reference_or_none(
                    settings,
                    registry,
                    production_id,
                    vault,
                    job,
                    brief,
                    report,
                    max_attempts,
                    begun.get(job.subject),
                )
            except storage_spend.SpendRefused as exc:
                report.stop_reason = str(exc)
                return None

    made = await job_stop.all_done(*(make(job) for job in to_make))
    for job, asset in zip(to_make, made, strict=True):
        if asset is not None:
            references[job.subject] = asset
    return references
