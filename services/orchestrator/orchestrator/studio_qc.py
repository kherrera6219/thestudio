"""studio_qc.py — Creative QC, the redo loop and the production run (build-out PR 8).

``run_qc`` reviews every shot's clip: the render worker samples keyframes, the
Creative QC role (a multimodal model) scores them against the brief and the
character and location references, and the verdict goes on the take and the
shot. Failed shots are regenerated with the reviewer's fix in their prompt;
safety problems, and shots that still fail after their redo, become decisions.

``run_production`` is the studio running on its own after the brief is
locked: shoot, QC with redos, render. It returns when the cut is in review or
when it needs a person.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import logging
import os
from datetime import UTC, datetime
from typing import Any

from . import storage_productions as sp
from . import (
    studio_final,
    studio_intake,
    studio_narration,
    studio_package,
    studio_render,
    studio_shoot,
    studio_sound,
)
from .studio import activity, edit, episode, routing
from .studio import qc as rules
from .studio import shoot as plan
from .studio.brief import normalize_brief
from .studio.direction import directed_brief
from .studio.media_providers import MediaProviderRegistry
from .studio.production_records import ProductionError

LOGGER = logging.getLogger(__name__)

CREATIVE_QC_AGENT_ID = "STUDIO-36-CREATIVE-QC"
# A shot no model could review stops the run for a person, unless this is set.
UNREVIEWED_ENV = "STUDIO_ALLOW_UNREVIEWED_QC"
MAX_REFERENCE_IMAGES = 3
REVIEWABLE = frozenset({"generated", "approved"})
# One clip's trouble. A render worker that can't be reached still ends the run.
UNREADABLE = (studio_render.RenderFailed, studio_render.MissingMedia)


def unreviewed_allowed() -> bool:
    """Whether a shot QC could not review may pass (always in a dry run)."""
    from . import studio_generation

    if studio_generation.provider_name() == "dry-run":
        return True
    return os.getenv(UNREVIEWED_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _clips_by_shot(
    production_plan: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    selected: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    by_id = {a["asset_id"]: a for a in assets}
    cut = edit.build_cut(production_plan, assets, selected_assets=selected)
    return {item.shot_id: by_id[item.asset_id] for item in cut.items if not item.still}


def _comparable_takes(
    takes: list[dict[str, Any]], assets_by_id: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The newest succeeded take per model, when at least two models made one."""
    newest: dict[str, dict[str, Any]] = {}
    for take in takes:
        asset = assets_by_id.get(str(take.get("asset_id") or ""))
        if take.get("status") not in {"succeeded", "selected"} or asset is None:
            continue
        if str(asset.get("uri") or "").startswith("dryrun://"):
            continue
        provider = str(take.get("provider") or "")
        if provider and int(take.get("take_number") or 0) >= int(
            newest.get(provider, {}).get("take_number") or 0
        ):
            newest[provider] = take
    return list(newest.values()) if len(newest) > 1 else []


async def compare_takes(
    settings: Any,
    production_id: str,
    shot: dict[str, Any],
    takes: list[dict[str, Any]],
    assets_by_id: dict[str, dict[str, Any]],
    **review_args: Any,
) -> tuple[dict[str, Any], rules.ShotReview, dict[str, Any]] | None:
    """Score each model's take, record the winner on the shot, return its clip and review."""
    reviews: dict[str, rules.ShotReview] = {}
    for take in takes:
        try:
            reviews[str(take["take_id"])] = await review_shot(
                settings, production_id, shot, assets_by_id[str(take["asset_id"])], **review_args
            )
        except UNREADABLE:
            # The other model's take can still win; with none left, the shot's clip is reviewed.
            LOGGER.warning(
                "take %s of shot %s could not be read", take["take_id"], shot["id"], exc_info=True
            )
    scored = [
        {**take, "score": reviews[str(take["take_id"])].overall}
        for take in takes
        if str(take["take_id"]) in reviews
    ]
    if not scored:
        return None
    winner = routing.pick_winner(scored)
    if winner is None:
        return None
    shot_type = str(((shot.get("metadata") or {}).get("route") or {}).get("shot_type") or "")
    record = {
        **routing.comparison_record(scored, winner, shot_type=shot_type),
        "at": datetime.now(UTC).isoformat(),
    }
    review = reviews[str(winner["take_id"])]
    clip = assets_by_id[str(winner["asset_id"])]
    await asyncio.to_thread(
        sp.merge_shot_metadata,
        settings,
        production_id,
        str(shot["id"]),
        {
            "model_comparison": record,
            "qc": {
                **review.to_dict(),
                "asset_id": clip["asset_id"],
                "at": record["at"],
                "compared": True,
            },
        },
    )
    return clip, review, record


async def _take_for(
    settings: Any, production_id: str, shot_id: str, asset_id: str
) -> dict[str, Any] | None:
    takes = await asyncio.to_thread(sp.list_takes, settings, production_id, shot_id)
    return next((t for t in takes if t.get("asset_id") == asset_id), None)


async def review_shot(
    settings: Any,
    production_id: str,
    shot: dict[str, Any],
    clip: dict[str, Any],
    *,
    brief: Any,
    references: dict[str, dict[str, Any]],
    neighbours: list[str],
    client: studio_render.RenderClient,
) -> rules.ShotReview:
    """Sample keyframes, ask Creative QC, and record the verdict on the take and the shot."""
    data = await asyncio.to_thread(studio_render.load_bytes, settings, str(clip["uri"]))
    sampled = await client.keyframes(
        {
            "name": edit.input_name(clip["asset_id"], clip["uri"]),
            "data": base64.b64encode(data).decode("ascii"),
            "count": 3,
        }
    )
    refs = plan.shot_references(shot, references)[:MAX_REFERENCE_IMAGES]
    loaded = await asyncio.to_thread(studio_shoot._loaded_references, settings, refs)
    prompt = rules.build_review_prompt(
        brief,
        shot,
        frames=list(sampled.get("frames") or []),
        references=[
            (
                str((ref.get("metadata") or {}).get("subject") or ref.get("role")),
                img["mimeType"],
                img["bytesBase64Encoded"],
            )
            for ref, img in loaded
        ],
        neighbours=neighbours,
    )
    raw, model = await studio_intake._call_json(CREATIVE_QC_AGENT_ID, prompt, "studio creative qc")
    review = rules.parse_review(str(shot["id"]), raw, model=model)
    sound = sampled.get("measurements") or {}
    take = await _take_for(settings, production_id, str(shot["id"]), str(clip["asset_id"]))
    if take is not None:
        notes = "; ".join(review.issues) or review.verdict
        await asyncio.to_thread(
            functools.partial(
                sp.update_take,
                settings,
                production_id,
                take["take_id"],
                score=review.overall,
                review_notes=f"QC {review.verdict}: {notes}"[:1000],
            )
        )
    await asyncio.to_thread(
        sp.merge_shot_metadata,
        settings,
        production_id,
        str(shot["id"]),
        {
            "qc": {
                **review.to_dict(),
                "asset_id": clip["asset_id"],
                "has_audio": sound.get("has_audio"),
                "at": datetime.now(UTC).isoformat(),
            }
        },
    )
    return review


async def _unreadable_clip(
    settings: Any, production_id: str, shot_id: str, exc: Exception
) -> dict[str, Any]:
    """The decision for a clip QC could not read; the other shots are still reviewed.

    A clip that is gone or is not a video needs filming again, so carrying on films it.
    After any other failure the clip may be fine, so carrying on reviews it again.
    """
    LOGGER.warning(
        "QC could not read the clip of shot %s in %s", shot_id, production_id, exc_info=exc
    )
    if isinstance(exc, (studio_render.UnreadableMedia, studio_render.MissingMedia)):
        await asyncio.to_thread(sp.set_shot_status, settings, production_id, shot_id, "rejected")
        reason = "the clip can't be read, so carrying on films this shot again"
    else:
        reason = "the clip could not be checked, so carrying on tries again"
    return {"shot_id": shot_id, "reason": reason, "issues": [str(exc)[:300]]}


async def _unfilmed_redos(
    settings: Any, production_id: str, shot_ids: list[str]
) -> list[dict[str, Any]]:
    """Decisions for shots whose redo did not make a new clip.

    The clip that failed review is still the shot's newest one, so passing the shot
    would put it in the cut.
    """
    plan_now = await asyncio.to_thread(sp.get_shot_plan, settings, production_id)
    status = {str(s["id"]): s.get("status") for scene in plan_now for s in scene.get("shots") or []}
    return [
        {
            "shot_id": sid,
            "reason": "the redo was not filmed",
            "issues": ["The last clip failed review and there is no new one yet"],
        }
        for sid in shot_ids
        if status.get(sid) != "generated"
    ]


@activity.step()
async def run_qc(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    client: studio_render.RenderClient,
    registry: MediaProviderRegistry | None = None,
    max_redos: int = rules.MAX_REDOS,
) -> dict[str, Any]:
    """Review every shot, regenerate the ones that fail, and report what needs a person."""
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] != "in_production":
        raise ProductionError(f"a {production['status']} production cannot go through QC")
    brief = directed_brief(production)
    redos: dict[str, int] = {}
    decisions: list[dict[str, Any]] = []
    final: dict[str, rules.ShotReview] = {}
    comparisons: dict[str, dict[str, Any]] = {}
    pending: set[str] | None = None  # None: every shot
    shoots: list[dict[str, Any]] = []
    for round_number in range(max_redos + 1):
        production_plan = await asyncio.to_thread(sp.get_shot_plan, settings, production_id)
        assets = await asyncio.to_thread(sp.list_assets, settings, production_id, limit=None)
        references = studio_shoot._existing_references(assets)
        selected = await asyncio.to_thread(
            studio_render._selected_assets, settings, production_id, production_plan
        )
        clips = _clips_by_shot(production_plan, assets, selected)
        assets_by_id = {a["asset_id"]: a for a in assets}
        shots = [s for scene in production_plan for s in scene.get("shots") or []]
        descriptions = [str(s.get("description") or "") for s in shots]
        to_redo: list[tuple[dict[str, Any], rules.ShotReview]] = []
        for index, shot in enumerate(shots):
            sid = str(shot["id"])
            if pending is not None and sid not in pending:
                continue
            if shot.get("status") not in REVIEWABLE or sid not in clips:
                continue
            if passed := rules.passed_review(shot, str(clips[sid]["asset_id"])):
                # Reviewing the same clip again could only replace a shot nobody asked to change.
                final[sid] = passed
                continue
            neighbours = (
                descriptions[max(0, index - 1) : index] + descriptions[index + 1 : index + 2]
            )
            review_args: dict[str, Any] = {
                "brief": brief,
                "references": references,
                "neighbours": neighbours,
                "client": client,
            }
            compared = None
            review: rules.ShotReview | None = None
            if not (shot.get("metadata") or {}).get("model_comparison"):
                takes = await asyncio.to_thread(sp.list_takes, settings, production_id, sid)
                candidates = _comparable_takes(takes, assets_by_id)
                if candidates:
                    compared = await compare_takes(
                        settings, production_id, shot, candidates, assets_by_id, **review_args
                    )
            if compared is not None:
                review = compared[1]
                comparisons[sid] = compared[2]
            else:
                try:
                    review = await review_shot(
                        settings, production_id, shot, clips[sid], **review_args
                    )
                except UNREADABLE as exc:
                    decisions.append(await _unreadable_clip(settings, production_id, sid, exc))
                    final[sid] = rules.ShotReview(sid, issues=[str(exc)[:300]])
                    continue
            final[sid] = review
            if review.verdict == rules.ESCALATE:
                decisions.append({"shot_id": sid, "reason": "safety", "issues": review.issues})
                # If a person carries on, the shot is filmed again and told what to avoid.
                await asyncio.to_thread(
                    sp.merge_shot_metadata,
                    settings,
                    production_id,
                    sid,
                    {"qc_feedback": rules.redo_feedback(review)},
                )
                await asyncio.to_thread(
                    sp.set_shot_status, settings, production_id, sid, "rejected"
                )
            elif review.verdict == rules.REDO:
                # A take a person chose stays chosen: the notes are kept, the clip is too.
                if not shot.get("selected_take_id"):
                    to_redo.append((shot, review))
            elif review.verdict == rules.UNREVIEWED and not unreviewed_allowed():
                # No model could look at the shot: a person decides, QC never passes it blind.
                decisions.append(
                    {
                        "shot_id": sid,
                        "reason": "not reviewed",
                        "issues": ["Creative QC's model could not review this shot"],
                    }
                )
        if not to_redo:
            break
        if round_number >= max_redos:
            for shot, review in to_redo:
                decisions.append(
                    {
                        "shot_id": str(shot["id"]),
                        "reason": "still failing after a redo",
                        "issues": review.issues,
                    }
                )
            break
        for shot, review in to_redo:
            sid = str(shot["id"])
            redos[sid] = redos.get(sid, 0) + 1
            patch: dict[str, Any] = {
                "qc_feedback": rules.redo_feedback(review),
                "qc_redos": redos[sid],
            }
            earlier = comparisons.get(sid) or (shot.get("metadata") or {}).get("model_comparison")
            if isinstance(earlier, dict) and earlier.get("winner_asset_id"):
                # The redo replaces the winning clip; the winning model stays.
                patch["model_comparison"] = {**earlier, "winner_asset_id": None}
            await asyncio.to_thread(
                sp.merge_shot_metadata,
                settings,
                production_id,
                sid,
                patch,
            )
            await asyncio.to_thread(sp.set_shot_status, settings, production_id, sid, "planned")
        shoot = await studio_shoot.run_shoot(settings, production_id, vault, registry=registry)
        shoots.append({k: shoot.get(k) for k in ("status", "shots_generated", "stop_reason")})
        decisions.extend(
            await _unfilmed_redos(settings, production_id, [str(s["id"]) for s, _ in to_redo])
        )
        if shoot.get("status") == "stopped_at_cap":
            decisions.append(
                {"reason": "stopped at the cap during redos", "detail": shoot.get("stop_reason")}
            )
            break
        pending = {str(shot["id"]) for shot, _ in to_redo}
    report = {
        "status": "needs_decision" if decisions else "passed",
        "reviewed_at": datetime.now(UTC).isoformat(),
        **rules.summarize(list(final.values())),
        "redos": redos,
        "redo_shoots": shoots,
        "decisions": decisions,
        "reviews": [r.to_dict() for r in final.values()],
    }
    final_plan = await asyncio.to_thread(sp.get_shot_plan, settings, production_id)
    recorded = routing.shot_comparisons(final_plan)
    if recorded:
        report["model_comparisons"] = recorded
        report["model_wins"] = routing.tally_wins(recorded)
    await asyncio.to_thread(
        functools.partial(sp.update_production, settings, production_id, metadata={"qc": report})
    )
    return report


@activity.step()
async def run_production(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    registry: MediaProviderRegistry | None = None,
    client: studio_render.RenderClient | None = None,
    redo_references: list[str] | None = None,
    film_without: list[str] | None = None,
) -> dict[str, Any]:
    """Shoot, review with redos, render, screen. Stops when it needs a person."""
    client = client or studio_render.default_client()
    steps: dict[str, Any] = {}

    async def finish(status: str) -> dict[str, Any]:
        report = {"status": status, "finished_at": datetime.now(UTC).isoformat(), **steps}
        await asyncio.to_thread(
            functools.partial(
                sp.update_production, settings, production_id, metadata={"pipeline": report}
            )
        )
        return report

    shoot = await studio_shoot.run_shoot(
        settings,
        production_id,
        vault,
        registry=registry,
        redo_references=redo_references,
        film_without=film_without,
        retry_rejected=True,
    )
    steps["shoot"] = {
        k: shoot.get(k)
        for k in ("status", "shots_generated", "references_made", "decisions", "stop_reason")
    }
    if shoot.get("status") != "complete":
        return await finish(f"shoot_{shoot.get('status')}")
    qc_report = await run_qc(settings, production_id, vault, client=client, registry=registry)
    steps["qc"] = {
        k: qc_report.get(k) for k in ("status", "counts", "averages", "redos", "decisions")
    }
    if qc_report["status"] != "passed":
        return await finish("needs_decision")
    voice_report = await studio_narration.run_narration(
        settings, production_id, vault, registry=registry
    )
    steps["narration"] = {
        k: voice_report.get(k)
        for k in ("status", "lines_made", "lines_existing", "voice", "problems", "long_lines")
    }
    if voice_report.get("status") != "complete":
        # A narrated shot without its line: a person decides before the render.
        return await finish("needs_decision")
    sound_report = await studio_sound.run_sound(settings, production_id, vault, registry=registry)
    steps["sound"] = {
        k: sound_report.get(k)
        for k in ("effects_made", "effects_existing", "score", "skipped", "problems")
    }
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError(f"production {production_id} not found")
    brief = normalize_brief({"title": production.get("title"), **(production.get("brief") or {})})[
        0
    ]
    if episode.uses_chapters(brief):
        steps["thumbnail"] = await studio_package.make_thumbnail(
            settings, production_id, vault, registry=registry
        )
    render_report = await studio_render.run_render(settings, production_id, client=client)
    steps["render"] = {
        k: render_report.get(k)
        for k in (
            "status",
            "duration_s",
            "masters",
            "chapters",
            "chapter_lines",
            "chapter_issues",
            "cutdowns",
        )
        if k in render_report
    }
    if render_report["status"] == "in_review" and render_report.get("masters"):
        # The Mix Reviewer and the Director screen the cut first; their notes only advise.
        final = await studio_final.review_cut(
            settings, production_id, render_report["masters"][0]["asset_id"], client=client
        )
        steps["final_review"] = {k: final.get(k) for k in ("status", "reason")}
    return await finish(render_report["status"])
