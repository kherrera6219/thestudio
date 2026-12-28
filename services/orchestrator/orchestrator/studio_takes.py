"""studio_takes.py: films one shot, from the Director of Photography's routing to its takes.

A shot goes to a video model by its type (``studio/routing.py``). With comparison on (the
production's ``metadata.compare_models`` or ``STUDIO_COMPARE_TAKES``: ``off``, ``sample`` or
``all``) it also gets a take from a second model, and Creative QC picks the winner. A shot
that already has a winner is redone on the winning model.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import functools
import logging
import random
from typing import Any, Final, Literal

from shared_runtime import config

from . import (
    job_stop,
    render_client,
    storage_shots,
    storage_spend,
    storage_takes,
    studio_generation,
    studio_jobs,
    studio_media,
    studio_references,
    work_pools,
)
from .studio import activity, edit, routing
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
from .studio.roster import STUDIO_ROSTER_BY_ID

LOGGER = logging.getLogger(__name__)

ROUTES_ENV: Final[str] = "STUDIO_VIDEO_ROUTES"
COMPARE_ENV: Final[str] = "STUDIO_COMPARE_TAKES"

# Between two attempts at a shot: a random pause up to this long, on top of the time the
# provider asks for. If it asks for more than the maximum, the shot stops trying it.
RETRY_PAUSE_S: Final[float] = 4.0
MAX_ASKED_WAIT_S: Final[float] = 120.0

# With fewer shots the first clip alone would only take time.
PILOT_FROM_SHOTS: Final[int] = 3
_SHAPE_WORDS: Final[dict[str, str]] = {"9:16": "upright", "16:9": "wide"}

# How one model's attempts at a shot ended. "stop" ends the whole shoot.
Outcome = Literal["ok", "failed", "decision", "stop"]


def comparison_mode(production: dict[str, Any]) -> str:
    """The production's own setting first, then the studio default."""
    own = (production.get("metadata") or {}).get("compare_models")
    return routing.compare_mode(own if own else config.choice(COMPARE_ENV))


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


@dataclasses.dataclass(slots=True)
class _Shot:
    """One shot, ready to film: what is asked for, from whom and with which references."""

    shot_id: str
    route: routing.ShotRoute
    media: MediaRequest
    references: list[dict[str, Any]]
    retry_after_s: float | None = None  # what the provider asked for when it last failed


async def stopped_within(stop: asyncio.Event, seconds: float) -> bool:
    """Wait, but no longer than until ``stop`` is set. True: it was."""
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        return False
    return True


class TakeRunner:
    """Films the shots of one shoot, several at a time, and writes the outcome to the report."""

    def __init__(
        self,
        settings: Any,
        registry: MediaProviderRegistry,
        production: dict[str, Any],
        vault: dict[str, str],
        shot_plan: list[dict[str, Any]],
        references: dict[str, dict[str, Any]],
        report: plan.ShootReport,
        *,
        max_parallel: int,
        max_attempts: int,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._production_id: str = production["production_id"]
        self._vault = vault
        self._references = references
        self._report = report
        self._max_attempts = max_attempts
        self._brief = directed_brief(production)
        self._aspect = plan.aspect_ratio(production)
        self._gate = asyncio.Semaphore(max(1, max_parallel))
        self._stop = asyncio.Event()
        self._available = registry.provider_names(MediaKind.VIDEO)
        self._routes = routing.parse_routes(config.text(ROUTES_ENV))
        self._compare = comparison_mode(production)
        # Models that turned down an order for its form, before they made anything.
        self._refused: set[str] = set()
        # The first clip of this run.
        self._pilot: dict[str, Any] | None = None
        self._first_in_scene = {
            str(shots[0]["id"]) for scene in shot_plan if (shots := scene.get("shots") or [])
        }

    async def film(self, shots: list[dict[str, Any]], *, pilot: bool = False) -> None:
        """Film every shot. An error in one stops the rest from starting; running clips finish.

        A person's Stop does the same. With ``pilot`` the first shot is filmed alone: what is
        wrong with every order shows on one clip, before the others are paid for.
        """
        signal = job_stop.current_stop.get()
        watch = asyncio.create_task(self._stop_with(signal)) if signal else None
        try:
            if pilot and len(shots) >= PILOT_FROM_SHOTS:
                await self._guarded(shots[0])
                await self._check_pilot(str(shots[0]["id"]))
                shots = shots[1:]
            await job_stop.all_done(*(self._guarded(shot) for shot in shots))
        finally:
            if watch is not None:
                watch.cancel()

    async def _stop_with(self, signal: job_stop.StopSignal) -> None:
        await signal.wait()
        self._stop.set()

    async def _check_pilot(self, shot_id: str) -> None:
        """Stop when the first clip does not have the film's shape: no other would."""
        shape = await self._shape_of(self._pilot) if self._pilot else ""
        if not shape or shape == self._aspect or self._stop.is_set():
            return
        self._stop.set()
        self._report.decisions.append(
            {
                "shot_id": shot_id,
                "reason": f"the first clip came back {_SHAPE_WORDS[shape]} but the film is "
                f"{_SHAPE_WORDS[self._aspect]}, so nothing else was filmed. Carrying on films "
                "it again.",
            }
        )
        await self._set_status(shot_id, "rejected")

    async def _shape_of(self, clip: dict[str, Any]) -> str:
        """The shape of the picture itself; "" when the clip can't be measured now."""
        try:
            data = await work_pools.media(studio_media.load_bytes, self._settings, clip["uri"])
            sampled = await render_client.default_client().keyframes(
                {
                    "name": edit.input_name(clip["asset_id"], clip["uri"]),
                    "data": base64.b64encode(data).decode("ascii"),
                    "count": 1,
                }
            )
        except Exception:
            # Creative QC reads every clip again and says what is wrong with it.
            LOGGER.info("the first clip of %s was not measured", self._production_id, exc_info=True)
            return ""
        measured = sampled.get("measurements") or {}
        width, height = int(measured.get("width") or 0), int(measured.get("height") or 0)
        if not width or not height:
            return ""
        return "9:16" if height > width else "16:9"

    async def _guarded(self, shot: dict[str, Any]) -> None:
        """An unexpected error ends one shot and stops the shoot.

        Without this, one error would end the run while the other shots kept generating
        (and spending) with nothing holding the production.
        """
        try:
            async with self._gate:
                if self._stop.is_set():
                    self._report.shots_skipped += 1
                    return
                with activity.for_shot(str(shot["id"])):
                    await self._film_shot(shot)
        except Exception as exc:
            LOGGER.exception("shot %s stopped the shoot", shot["id"])
            self._stop.set()
            self._report.failures.append(
                {"shot_id": str(shot["id"]), "error": f"{type(exc).__name__}: {exc}"[:300]}
            )

    async def _film_shot(self, raw: dict[str, Any]) -> None:
        shot = await self._prepare(raw)
        if shot is None:
            return
        await asyncio.to_thread(
            storage_shots.merge_shot_metadata,
            self._settings,
            self._production_id,
            shot.shot_id,
            {"route": shot.route.to_dict()},
        )
        await self._set_status(shot.shot_id, "generating")
        outcomes = [await self._attempts(shot, shot.route.provider)]
        second = shot.route.alternate
        if outcomes[0] == "failed" and not second:
            # The routed model failed every attempt: fall back to another model.
            second = next((n for n in self._available if n != shot.route.provider), "")
        if second and outcomes[0] in {"ok", "failed"} and not self._stop.is_set():
            outcomes.append(await self._attempts(shot, second, alternate=True))
        if "ok" in outcomes:
            await self._set_status(shot.shot_id, "generated")
            self._report.shots_generated += 1
            if shot.route.alternate and outcomes.count("ok") > 1:
                self._report.shots_compared += 1
            return
        await self._set_status(shot.shot_id, "rejected" if "decision" in outcomes else "planned")

    async def _set_status(self, shot_id: str, status: str) -> None:
        await asyncio.to_thread(
            storage_shots.set_shot_status, self._settings, self._production_id, shot_id, status
        )

    async def _prepare(self, raw: dict[str, Any]) -> _Shot | None:
        """Route the shot and load its references. ``None``: a picture is missing, so nothing is
        filmed until a person decides."""
        shot_id = str(raw["id"])
        route = route_for_shot(
            raw,
            self._available,
            routes=self._routes,
            compare=routing.wants_comparison(
                self._compare, first_in_scene=shot_id in self._first_in_scene
            ),
        )
        refs = plan.shot_references(raw, self._references)
        loaded = await work_pools.media(studio_references.loaded_references, self._settings, refs)
        if lost := studio_references.unloaded(refs, loaded):
            # Filming now would pay for a clip without the look it was planned with.
            self._stop.set()
            await self._ask_about(lost)
            return None
        media = MediaRequest(
            kind=MediaKind.VIDEO,
            prompt=plan.shot_prompt(raw, self._brief),
            duration_s=float(raw["duration_s"]),
            aspect_ratio=self._aspect,
            style=str(raw.get("style") or ""),
            options={"reference_images": [image for _asset, image in loaded]} if loaded else {},
        )
        return _Shot(shot_id=shot_id, route=route, media=media, references=refs)

    async def _ask_about(self, lost: list[dict[str, Any]]) -> None:
        for asset in lost:
            gone = await asyncio.to_thread(studio_references.picture_gone, self._settings, asset)
            studio_references.reference_missing(
                self._report,
                str((asset.get("metadata") or {}).get("subject") or ""),
                "its stored picture is gone" if gone else "its picture could not be loaded",
                remake=gone,
            )

    async def _attempts(self, shot: _Shot, provider: str, *, alternate: bool = False) -> Outcome:
        """Run one model's attempts for a shot."""
        if provider in self._refused:
            return "failed"  # each try would pay for a rights check first
        for attempt in range(1, self._max_attempts + 1):
            outcome = await self._one_take(shot, provider, attempt, alternate=alternate)
            if outcome is not None:
                return outcome
            if attempt < self._max_attempts and not await self._pause(shot, provider, attempt):
                break
        return "failed"

    async def _pause(self, shot: _Shot, provider: str, attempt: int) -> bool:
        """Wait before the next attempt. False: do not make one."""
        asked = shot.retry_after_s or 0.0
        if asked > MAX_ASKED_WAIT_S:
            note = f"{provider} asks to wait {asked:.0f} s before another try, so it was not tried"
            self._note_failure(shot, provider, attempt, note)
            return False
        pause = asked + random.uniform(0.0, RETRY_PAUSE_S)  # nosec B311 - only spreads load
        return not await stopped_within(self._stop, pause)

    async def _one_take(
        self, shot: _Shot, provider: str, attempt: int, *, alternate: bool
    ) -> Outcome | None:
        """Film and record one take. ``None``: it failed, and the model may try again."""
        take = await self._start_take(shot, provider, attempt)
        try:
            asset = await studio_jobs.run_job(
                self._settings,
                self._registry,
                self._production_id,
                dataclasses.replace(shot.media, provider=provider),
                self._vault,
                role="clip",
                shot_id=shot.shot_id,
                metadata={"take_id": take["take_id"]},
                owner=STUDIO_ROSTER_BY_ID[shot.route.specialist_id].short_code,
            )
        except job_stop.StopRequested:
            await self._fail_take(take, "stopped before it was sent")
            self._stop.set()
            return "stop"
        except storage_spend.SpendRefused as exc:
            await self._fail_take(take, f"stopped at cap: {exc}")
            self._report.stop_reason = str(exc)
            self._stop.set()
            return "stop"
        except (
            studio_generation.GenerationBlocked,
            studio_generation.GenerationEscalated,
        ) as exc:
            await self._fail_take(take, str(exc))
            if alternate:
                # The shot still has its main take; a refusing alternate is just a loss.
                self._note_failure(shot, provider, attempt, f"alternate refused: {exc}")
                return "failed"
            self._report.decisions.append({"shot_id": shot.shot_id, "reason": str(exc)})
            return "decision"
        except (ProviderError, studio_jobs.StorageUnavailable) as exc:
            await self._fail_take(take, str(exc)[:500])
            self._note_failure(shot, provider, attempt, str(exc))
            shot.retry_after_s = getattr(exc, "retry_after_s", None)
            return self._after_loss(shot, provider, exc, alternate=alternate)
        except Exception as exc:
            await self._fail_take(take, type(exc).__name__)
            raise
        await asyncio.to_thread(
            functools.partial(
                storage_takes.update_take,
                self._settings,
                self._production_id,
                take["take_id"],
                status="succeeded",
                asset_id=asset["asset_id"],
            )
        )
        self._pilot = self._pilot or asset
        self._report.spent_usd += float(asset.get("cost_usd") or 0)
        made = self._report.takes_by_provider
        made[provider] = made.get(provider, 0) + 1
        return "ok"

    def _after_loss(
        self, shot: _Shot, provider: str, exc: Exception, *, alternate: bool
    ) -> Outcome | None:
        """What a provider or storage error means for the shot. ``None``: try again."""
        if isinstance(exc, studio_jobs.StorageUnavailable):
            # The clip was paid for and could not be kept; so would the next one be.
            self._stop.set()
            return "failed"
        if isinstance(exc, ProviderRejected):
            self._turned_down(provider, str(exc))
            return "failed"
        if not isinstance(exc, ProviderCharged):
            return None
        # Another try could buy the same clip twice, so a person decides.
        if alternate:
            return "failed"
        self._report.decisions.append(
            {
                "shot_id": shot.shot_id,
                "reason": f"{provider} may have charged for this shot, but no clip "
                f"came back ({str(exc)[:200]}). Carrying on films it again.",
            }
        )
        return "decision"

    def _turned_down(self, provider: str, reason: str) -> None:
        """An order was not accepted. When no model takes any, the shoot ends and says why.

        A model that already made a clip in this run takes orders, so then it is this shot.
        """
        if self._report.takes_by_provider.get(provider):
            return
        self._refused.add(provider)
        if self._refused.issuperset(self._available):
            self._report.refusal = reason[:300]
            self._stop.set()

    async def _start_take(self, shot: _Shot, provider: str, attempt: int) -> dict[str, Any]:
        take = await asyncio.to_thread(
            functools.partial(
                storage_takes.record_take,
                self._settings,
                self._production_id,
                shot.shot_id,
                status="running",
                prompt=shot.media.prompt,
                provider=provider,
                model=self._registry.provider_for(MediaKind.VIDEO, provider).model,
                metadata={
                    "attempt": attempt,
                    "references": [r.get("asset_id") for r in shot.references],
                    "specialist": shot.route.specialist_id,
                    "compared": bool(shot.route.alternate),
                },
            )
        )
        self._report.takes += 1
        return take

    async def _fail_take(self, take: dict[str, Any], note: str) -> None:
        await asyncio.to_thread(
            functools.partial(
                storage_takes.update_take,
                self._settings,
                self._production_id,
                take["take_id"],
                status="failed",
                review_notes=note,
            )
        )

    def _note_failure(self, shot: _Shot, provider: str, attempt: int, error: str) -> None:
        self._report.failures.append(
            {
                "shot_id": shot.shot_id,
                "provider": provider,
                "attempt": attempt,
                "error": error[:300],
            }
        )
