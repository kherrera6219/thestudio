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
import functools
import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from shared_runtime import config

from . import (
    job_stop,
    render_client,
    spend_settling,
    storage_assets,
    storage_shots,
    storage_spend,
    storage_takes,
    studio_dailies,
    studio_final,
    studio_fix_plan,
    studio_frames,
    studio_media,
    studio_narration,
    studio_package,
    studio_references,
    studio_render,
    studio_shoot,
    studio_shot_review,
    studio_sound,
)
from . import storage_productions as sp
from .studio import activity, edit, episode, progress, retakes, routing
from .studio import qc as rules
from .studio.brief import normalize_brief
from .studio.direction import directed_brief
from .studio.media_providers import MediaProviderRegistry
from .studio.production_records import ProductionError
from .studio.timeline import MAX_REPAIR_S

LOGGER = logging.getLogger(__name__)

# A shot no model could review stops the run for a person, unless this is set.
UNREVIEWED_ENV = "STUDIO_ALLOW_UNREVIEWED_QC"
REVIEWABLE = frozenset({"generated", "approved"})
# Reviewers at work at once. Each one holds about five times what its review costs in the end.
MAX_REVIEWERS = 4
AT_A_CUT = "does not go on from the shot next to it"
STILL_FAILING = "still failing after a redo"
MOST_FAILED = "most clips failed, so none is made again before you have read why"
NO_MONEY = "what is left under the cap does not pay for new takes, so none was started"


def unreviewed_allowed() -> bool:
    """Whether a shot QC could not review may pass (always in a dry run or a sample film)."""
    from . import studio_generation

    if studio_generation.provider_name() in studio_generation.FREE_PROVIDERS:
        return True
    return config.flag(UNREVIEWED_ENV)


def _clips_by_shot(
    production_plan: list[dict[str, Any]],
    assets: list[dict[str, Any]],
    selected: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    by_id = {a["asset_id"]: a for a in assets}
    cut = edit.build_cut(production_plan, assets, selected_assets=selected)
    return {item.shot_id: by_id[item.asset_id] for item in cut.items if not item.still}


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
    if isinstance(exc, (render_client.UnreadableMedia, studio_media.MissingMedia)):
        await asyncio.to_thread(
            storage_shots.set_shot_status, settings, production_id, shot_id, "rejected"
        )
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
    plan_now = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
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


@dataclass
class _Findings:
    """What a QC run has found so far, over all its rounds."""

    final: dict[str, rules.ShotReview] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    comparisons: dict[str, dict[str, Any]] = field(default_factory=dict)
    redos: dict[str, int] = field(default_factory=dict)
    shoots: list[dict[str, Any]] = field(default_factory=list)
    unreadable: dict[str, dict[str, Any]] = field(default_factory=dict)
    watched: int = 0  # clips looked at in this run


@dataclass(frozen=True)
class _Round:
    """The shots and their clips as they are at the start of one round."""

    settings: Any
    production_id: str
    brief: Any
    client: render_client.RenderClient
    shots: list[dict[str, Any]]
    clips: dict[str, dict[str, Any]]
    assets_by_id: dict[str, dict[str, Any]]
    references: Any
    before: dict[str, str]  # each shot that goes on in the place of the one before it

    @classmethod
    async def load(cls, settings: Any, production_id: str, brief: Any, client: Any) -> _Round:
        plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
        assets = await asyncio.to_thread(
            storage_assets.list_assets, settings, production_id, limit=None
        )
        selected = await asyncio.to_thread(
            storage_takes.selected_assets, settings, production_id, plan
        )
        return cls(
            settings=settings,
            production_id=production_id,
            brief=brief,
            client=client,
            shots=[s for scene in plan for s in scene.get("shots") or []],
            clips=_clips_by_shot(plan, assets, selected),
            assets_by_id={a["asset_id"]: a for a in assets},
            references=studio_references.existing_references(assets),
            before=retakes.follows(plan),
        )

    async def _end_of_the_one_before(self, sid: str) -> dict[str, Any] | None:
        earlier = self.before.get(sid, "")
        if earlier not in self.clips:
            return None
        shot = next(s for s in self.shots if str(s["id"]) == earlier)
        return await studio_frames.last_frame(self.settings, self.clips[earlier], shot, self.client)

    async def review(self, index: int, found: _Findings) -> rules.ShotReview | None:
        """Review one shot's clip, or pick the best of its takes; None when it can't be read."""
        shot = self.shots[index]
        sid = str(shot["id"])
        around = self.shots[max(0, index - 1) : index] + self.shots[index + 1 : index + 2]
        review_args: dict[str, Any] = {
            "brief": self.brief,
            "references": self.references,
            "neighbours": [str(s.get("description") or "") for s in around],
            "client": self.client,
            "before": await self._end_of_the_one_before(sid),
        }
        if not (shot.get("metadata") or {}).get("model_comparison"):
            takes = await asyncio.to_thread(
                storage_takes.list_takes, self.settings, self.production_id, sid
            )
            candidates = studio_shot_review._comparable_takes(takes, self.assets_by_id)
            compared = candidates and await studio_shot_review.compare_takes(
                self.settings,
                self.production_id,
                shot,
                candidates,
                self.assets_by_id,
                **review_args,
            )
            if compared:
                found.comparisons[sid] = compared[2]
                return compared[1]
        try:
            return await studio_shot_review.review_shot(
                self.settings, self.production_id, shot, self.clips[sid], **review_args
            )
        except studio_shot_review.UNREADABLE as exc:
            found.unreadable[sid] = await _unreadable_clip(
                self.settings, self.production_id, sid, exc
            )
            return None

    async def _review_at_once(
        self, indexes: list[int], found: _Findings
    ) -> dict[int, rules.ShotReview | None]:
        """Review these shots side by side.

        Together the reviewers hold more money than they spend. One that finds nothing left
        under the cap tries again by itself once the others are done.
        """
        gate = asyncio.Semaphore(MAX_REVIEWERS)
        reviews: dict[int, rules.ShotReview | None] = {}
        refused: list[int] = []

        async def one(index: int) -> None:
            async with gate:
                job_stop.check()
                with activity.for_shot(str(self.shots[index]["id"])):
                    try:
                        reviews[index] = await self.review(index, found)
                    except storage_spend.SpendRefused:
                        refused.append(index)

        await job_stop.all_done(*(one(index) for index in indexes))
        for index in sorted(refused):
            job_stop.check()
            with activity.for_shot(str(self.shots[index]["id"])):
                reviews[index] = await self.review(index, found)
        return reviews

    async def review_all(
        self, only: set[str] | None, found: _Findings
    ) -> list[tuple[dict[str, Any], rules.ShotReview]]:
        """Review the shots named in ``only`` (None: every shot); return those to film again."""
        job_stop.check()
        to_review: list[int] = []
        for index, shot in enumerate(self.shots):
            sid = str(shot["id"])
            if only is not None and sid not in only:
                continue
            if shot.get("status") not in REVIEWABLE or sid not in self.clips:
                continue
            if passed := rules.passed_review(shot, str(self.clips[sid]["asset_id"])):
                # Reviewing the same clip again could only replace a shot nobody asked to change.
                found.final[sid] = passed
                continue
            to_review.append(index)
        reviews = await self._review_at_once(to_review, found)
        found.watched += len(to_review)
        to_redo: list[tuple[dict[str, Any], rules.ShotReview]] = []
        for index in to_review:
            shot, review = self.shots[index], reviews[index]
            sid = str(shot["id"])
            if review is None:
                unreadable = found.unreadable.pop(sid)
                found.decisions.append(unreadable)
                found.final[sid] = rules.ShotReview(sid, issues=unreadable["issues"])
                continue
            found.final[sid] = review
            if review.verdict == rules.ESCALATE:
                found.decisions.append(
                    {"shot_id": sid, "reason": "safety", "issues": review.issues}
                )
                # If a person carries on, the shot is filmed again and told what to avoid.
                await self.send_back(shot, "rejected", review)
            elif review.verdict == rules.REDO:
                # A take a person chose stays chosen: the notes are kept, the clip is too.
                if not shot.get("selected_take_id"):
                    to_redo.append((shot, review))
            elif review.verdict == rules.UNREVIEWED and not unreviewed_allowed():
                # No model could look at the shot: a person decides, QC never passes it blind.
                found.decisions.append(
                    {
                        "shot_id": sid,
                        "reason": "not reviewed",
                        "issues": ["Creative QC's model could not review this shot"],
                    }
                )
        return to_redo

    async def send_back(
        self, shot: dict[str, Any], status: str, review: rules.ShotReview, **metadata: Any
    ) -> None:
        """Give a shot its new status and the order for its next take."""
        sid = str(shot["id"])
        clip = self.clips.get(sid)
        fix = rules.fix_of(review)
        order = retakes.order(
            shot,
            str((clip or {}).get("asset_id") or ""),
            replace(fix, method=retakes.method_for(fix.method, clip, longest_s=MAX_REPAIR_S)),
            by="review",
            at=datetime.now(UTC).isoformat(),
        )
        patch = {"qc_feedback": rules.redo_feedback(review), retakes.RETAKE: order, **metadata}
        await asyncio.to_thread(
            storage_shots.merge_shot_metadata, self.settings, self.production_id, sid, patch
        )
        await asyncio.to_thread(
            storage_shots.set_shot_status, self.settings, self.production_id, sid, status
        )


async def _agree_on_fixes(
    this_round: _Round,
    found: _Findings,
    to_redo: list[tuple[dict[str, Any], rules.ShotReview]],
) -> None:
    """Let the reviewers watch the draft together and put what they agree on into the fixes.

    A clip that passed by itself but breaks the story at a cut waits for a person's word.
    """
    if not found.watched:
        return
    held = [sid for sid, review in found.final.items() if review.verdict == rules.ESCALATE]
    again = [str(shot["id"]) for shot, _ in to_redo]
    fixes = await studio_dailies.compare_notes(
        this_round.settings,
        this_round.production_id,
        this_round.brief,
        [review for review in found.final.values() if review.scores],
        again + held,
        client=this_round.client,
    )
    shots = {str(shot["id"]): shot for shot in this_round.shots}
    for sid, fix in fixes.items():
        review, shot = found.final[sid], shots[sid]
        if sid in again + held:
            rules.agree(review, fix)
            if sid in held:
                await this_round.send_back(shot, "rejected", review)
        # Not a clip that a person chose.
        elif fix.movement and shot["status"] != "approved" and not shot.get("selected_take_id"):
            rules.breaks_the_cut(review, fix)
            found.decisions.append({"shot_id": sid, "reason": AT_A_CUT, "issues": review.issues})
            qc = {**review.to_dict(), "asset_id": this_round.clips[sid]["asset_id"]}
            await this_round.send_back(shot, "rejected", review, qc=qc)


async def _ask_first(
    this_round: _Round,
    to_redo: list[tuple[dict[str, Any], rules.ShotReview]],
    found: _Findings,
    reason: str,
) -> None:
    """Leave the failed shots to a person, each with its order for the next take."""
    for shot, review in to_redo:
        await this_round.send_back(shot, "rejected", review)
        found.decisions.append(
            {"shot_id": str(shot["id"]), "reason": reason, "issues": review.issues}
        )


async def _film_again(
    this_round: _Round,
    vault: dict[str, str],
    registry: MediaProviderRegistry | None,
    to_redo: list[tuple[dict[str, Any], rules.ShotReview]],
    found: _Findings,
) -> bool:
    """Film the failed shots again; False when the money ran out."""
    settings, production_id = this_round.settings, this_round.production_id
    for shot, review in to_redo:
        sid = str(shot["id"])
        found.redos[sid] = found.redos.get(sid, 0) + 1
        metadata: dict[str, Any] = {"qc_redos": found.redos[sid]}
        earlier = found.comparisons.get(sid) or (shot.get("metadata") or {}).get("model_comparison")
        if isinstance(earlier, dict) and earlier.get("winner_asset_id"):
            # The redo replaces the winning clip; the winning model stays.
            metadata["model_comparison"] = {**earlier, "winner_asset_id": None}
        await this_round.send_back(shot, "planned", review, **metadata)
    shoot = await studio_shoot.run_shoot(settings, production_id, vault, registry=registry)
    found.shoots.append({k: shoot.get(k) for k in ("status", "shots_generated", "stop_reason")})
    found.decisions.extend(
        await _unfilmed_redos(settings, production_id, [str(s["id"]) for s, _ in to_redo])
    )
    if shoot.get("status") == "stopped_at_cap":
        found.decisions.append(
            {"reason": "stopped at the cap during redos", "detail": shoot.get("stop_reason")}
        )
        return False
    return True


@activity.step(doing="checking the shots")
async def run_qc(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    *,
    client: render_client.RenderClient,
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
    found = _Findings()
    pending: set[str] | None = None  # None: every shot
    for round_number in range(max_redos + 1):
        this_round = await _Round.load(settings, production_id, brief, client)
        to_redo = await this_round.review_all(pending, found)
        await _agree_on_fixes(this_round, found, to_redo)
        if not to_redo:
            break
        if round_number >= max_redos:
            await _ask_first(this_round, to_redo, found, STILL_FAILING)
            break
        # Those that wait for a person count too: they are filmed again as well.
        held = sum(1 for r in found.final.values() if r.verdict == rules.ESCALATE)
        if retakes.most_failed(len(to_redo) + held, len(found.final)):
            await _ask_first(this_round, to_redo, found, MOST_FAILED)
            break
        if not await studio_fix_plan.money_for(
            settings, production, vault, registry, [shot for shot, _ in to_redo]
        ):
            await _ask_first(this_round, to_redo, found, NO_MONEY)
            break
        if not await _film_again(this_round, vault, registry, to_redo, found):
            break
        pending = {str(shot["id"]) for shot, _ in to_redo}
    report = {
        "status": "needs_decision" if found.decisions else "passed",
        "reviewed_at": datetime.now(UTC).isoformat(),
        **rules.summarize(list(found.final.values())),
        "redos": found.redos,
        "redo_shoots": found.shoots,
        "decisions": found.decisions,
        "reviews": [r.to_dict() for r in found.final.values()],
    }
    final_plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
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
    client: render_client.RenderClient | None = None,
    redo_references: list[str] | None = None,
    film_without: list[str] | None = None,
    use_pictures: list[str] | None = None,
) -> dict[str, Any]:
    """Shoot, review with redos, render, screen. Stops when it needs a person."""
    client = client or render_client.default_client()
    steps: dict[str, Any] = {}

    async def finish(status: str) -> dict[str, Any]:
        report = {"status": status, "finished_at": datetime.now(UTC).isoformat(), **steps}
        await spend_settling.finish(
            sp.update_production, settings, production_id, metadata={"pipeline": report}
        )
        return report

    try:
        with progress.measured(*progress.AFTER_THE_SHOTS):
            status = await _run_steps(
                settings,
                production_id,
                vault,
                steps,
                registry=registry,
                client=client,
                redo_references=redo_references,
                film_without=film_without,
                use_pictures=use_pictures,
            )
        if status != "in_review":
            # Whatever stopped the run, the person can watch what there is.
            await studio_dailies.draft_or_none(settings, production_id, client=client)
        return await finish(status)
    except job_stop.StopRequested, asyncio.CancelledError:
        # A shutdown leaves no report: the job's record says that it was interrupted.
        if job_stop.asked():
            await finish("stopped")
        raise


async def _run_steps(
    settings: Any,
    production_id: str,
    vault: dict[str, str],
    steps: dict[str, Any],
    *,
    registry: MediaProviderRegistry | None,
    client: render_client.RenderClient,
    redo_references: list[str] | None,
    film_without: list[str] | None,
    use_pictures: list[str] | None,
) -> str:
    """The steps of a production run, each one's outcome in ``steps``. Returns the status."""
    shoot = await studio_shoot.run_shoot(
        settings,
        production_id,
        vault,
        registry=registry,
        redo_references=redo_references,
        film_without=film_without,
        use_pictures=use_pictures,
        retry_rejected=True,
    )
    steps["shoot"] = {
        k: shoot.get(k)
        for k in (
            "status",
            "shots_generated",
            "references_made",
            "decisions",
            "stop_reason",
            "refusal",
        )
    }
    if shoot.get("status") != "complete":
        return f"shoot_{shoot.get('status')}"
    qc_report = await run_qc(settings, production_id, vault, client=client, registry=registry)
    steps["qc"] = {
        k: qc_report.get(k) for k in ("status", "counts", "averages", "redos", "decisions")
    }
    if qc_report["status"] != "passed":
        return "needs_decision"
    voice_report = await studio_narration.run_narration(
        settings, production_id, vault, registry=registry
    )
    steps["narration"] = {
        k: voice_report.get(k)
        for k in ("status", "lines_made", "lines_existing", "voice", "problems", "long_lines")
    }
    if voice_report.get("status") != "complete":
        # A narrated shot without its line: a person decides before the render.
        return "needs_decision"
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
    with progress.part(progress.RENDER):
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
    return str(render_report["status"])
