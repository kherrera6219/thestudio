"""studio_flow.py: the Flow Master at work (rules and prompts in ``studio/flow.py``).

``plan_joins`` runs once, when the script is approved. ``check_cuts`` runs in quality control and
looks only at cuts whose two clips have not been seen together yet. Neither can fail a run: a
film without them is made as before.
"""

from __future__ import annotations

import asyncio
import base64
import functools
import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from . import job_stop, render_client, storage_spend, studio_intake, studio_media, work_pools
from . import storage_productions as sp
from .llm_delegation.config import thinking
from .studio import activity, edit, progress
from .studio import flow as rules
from .studio.brief import ProductionBrief
from .studio.shots import Scene, Shot

LOGGER = logging.getLogger(__name__)

FLOW_MASTER_AGENT_ID: Final[str] = "STUDIO-15-CONTINUITY"
MAX_LOADING: Final[int] = 3


async def plan_joins(brief: ProductionBrief, scenes: list[Scene]) -> None:
    """Write on each shot how it opens and ends. A shot nobody planned stays as it was."""
    shots = [(scene, shot) for scene in scenes for shot in scene.shots]
    if len(shots) < 2:
        return
    batches = [shots[at : at + rules.PLAN_BATCH] for at in range(0, len(shots), rules.PLAN_BATCH)]
    progress.expect(*[progress.FLOW] * (len(batches) - 1))
    before: Shot | None = None
    for batch in batches:
        with thinking("low"):
            raw, _model = await studio_intake._call_json(
                FLOW_MASTER_AGENT_ID,
                rules.build_plan_prompt(brief, batch, before=before),
                progress.FLOW,
            )
        planned = rules.parse_plan(raw)
        for _scene, shot in batch:
            shot.flow = planned.get(shot.id, shot.flow)
        before = batch[-1][1]


async def _pictures(
    settings: Any,
    client: render_client.RenderClient,
    item: edit.CutItem,
    sides: tuple[bool, bool],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The opening and the ending of one clip, as ``sides`` asks for them."""
    opening = rules.opening_times(item) if sides[0] else []
    ending = rules.ending_times(item) if sides[1] else []
    data = await work_pools.media(studio_media.load_bytes, settings, item.uri)
    sampled = await client.keyframes(
        {
            "name": edit.input_name(item.asset_id, item.uri),
            "data": base64.b64encode(data).decode("ascii"),
            "at_s": [*opening, *ending],
        }
    )
    frames = [dict(f) for f in sampled.get("frames") or []]
    return frames[: len(opening)], frames[len(opening) :]


async def _look(
    settings: Any,
    brief: ProductionBrief,
    found: Sequence[rules.Meeting],
    shots: Mapping[str, Mapping[str, Any]],
    client: render_client.RenderClient,
) -> tuple[list[dict[str, Any]] | None, str]:
    """One look at up to ``CHECK_BATCH`` cuts."""
    items = {i.shot_id: i for cut in found for i in (cut.before, cut.after)}
    opens = {cut.after.shot_id for cut in found}
    ends = {cut.before.shot_id for cut in found}
    gate = asyncio.Semaphore(MAX_LOADING)
    openings: dict[str, list[dict[str, Any]]] = {}
    endings: dict[str, list[dict[str, Any]]] = {}

    async def load(sid: str, item: edit.CutItem) -> None:
        async with gate:
            openings[sid], endings[sid] = await _pictures(
                settings, client, item, (sid in opens, sid in ends)
            )

    await job_stop.all_done(*(load(sid, item) for sid, item in items.items()))
    prompt = rules.build_check_prompt(brief, found, shots, endings, openings)
    with thinking("low"):
        raw, model = await studio_intake._call_json(FLOW_MASTER_AGENT_ID, prompt, progress.CUTS)
    return rules.parse_check(raw, found), model


class Footage(Protocol):
    """The clips of a film as quality control has them."""

    @property
    def settings(self) -> Any: ...
    @property
    def production_id(self) -> str: ...
    @property
    def brief(self) -> ProductionBrief: ...
    @property
    def plan(self) -> Sequence[Mapping[str, Any]]: ...
    @property
    def cut(self) -> edit.Cut: ...


@activity.step("CONTINUITY", doing="checking how the shots join")
async def check_cuts(
    footage: Footage, *, client: render_client.RenderClient
) -> list[dict[str, Any]]:
    """Look at the cuts nobody has looked at. Returns what was found at every cut."""
    settings, production_id = footage.settings, footage.production_id
    brief, plan, cut = footage.brief, footage.plan, footage.cut
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    looked = rules.known(((production or {}).get("metadata") or {}).get(rules.REPORT))
    here = rules.meetings(cut, plan)
    if not here:
        return []
    new = [meeting for meeting in here if meeting.key not in looked]
    shots = {str(s["id"]): s for scene in plan for s in scene.get("shots") or []}
    report: dict[str, Any] = {"at": datetime.now(UTC).isoformat(), "status": "checked"}
    try:
        for at in range(0, len(new), rules.CHECK_BATCH):
            job_stop.check()
            part = new[at : at + rules.CHECK_BATCH]
            answer, model = await _look(settings, brief, part, shots, client)
            if answer is None:
                report |= {"status": "not_checked", "reason": "no model could look at the cuts"}
                break
            report["model"] = model
            looked |= {(r["before_asset"], r["after_asset"]): r for r in answer}
    except storage_spend.SpendRefused as exc:
        report |= {"status": "not_checked", "reason": f"stopped at cap: {exc}"}
    except Exception as exc:
        LOGGER.warning("the cuts of %s could not be checked", production_id, exc_info=True)
        report |= {
            "status": "not_checked",
            "reason": f"the cuts could not be looked at ({type(exc).__name__})",
        }
    report["cuts"] = [looked[meeting.key] for meeting in here if meeting.key in looked]
    if new:
        await asyncio.to_thread(
            functools.partial(
                sp.update_production, settings, production_id, metadata={rules.REPORT: report}
            )
        )
    return list(report["cuts"])
