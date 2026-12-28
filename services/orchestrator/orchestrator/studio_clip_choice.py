"""studio_clip_choice.py: what the client says about one clip, or about every clip.

A run that stops for the client shows each clip with what the reviewers found. The client may
accept a clip that they turned down, have it changed or filmed again with a note, or leave the
shot out. A note for the whole film goes to everyone who films or reviews from then on. None
of this films or pays anything; the next run does.
"""

from __future__ import annotations

import asyncio
import functools
from datetime import UTC, datetime
from typing import Any, Final

from . import storage_assets, storage_shots, storage_takes
from . import storage_productions as sp
from .studio import edit, retakes
from .studio import qc as rules
from .studio.production_records import ProductionError
from .studio.shoot import left_out
from .studio.timeline import MAX_REPAIR_S

ACCEPT: Final[str] = "accept"
LEAVE_OUT: Final[str] = "leave_out"
PUT_BACK: Final[str] = "put_back"
CHOICES: Final[tuple[str, ...]] = (
    ACCEPT,
    retakes.CHANGE,
    retakes.REFILM,
    LEAVE_OUT,
    PUT_BACK,
)
# Before the brief is locked the Producer takes notes; after the cut, the screening does.
STATUSES: Final[frozenset[str]] = frozenset({"brief_locked", "in_production"})


async def _open(settings: Any, production_id: str) -> dict[str, Any]:
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] not in STATUSES:
        raise ProductionError("notes for the clips are for a film that is being made")
    return production


async def _log(
    settings: Any, production: dict[str, Any], action: str, detail: dict[str, Any], **change: Any
) -> None:
    await asyncio.to_thread(
        functools.partial(
            sp.update_production,
            settings,
            production["production_id"],
            decision=sp.Decision(action, production["status"], detail),
            **change,
        )
    )


async def set_film_note(settings: Any, production_id: str, text: str) -> dict[str, Any]:
    """Keep the client's note for every clip; an empty one takes it away."""
    production = await _open(settings, production_id)
    note = {
        "text": text.strip()[: retakes.MAX_NOTE_CHARS],
        "at": datetime.now(UTC).isoformat(),
    }
    await _log(
        settings,
        production,
        "film_note",
        {"notes": note["text"]},
        metadata={retakes.CLIENT_NOTE: note},
    )
    return {"production_id": production_id, **note}


async def _clip_of(
    settings: Any, production_id: str, plan: list[dict[str, Any]], shot_id: str
) -> dict[str, Any] | None:
    """The clip the client watched: the chosen or newest one, rejected or not."""
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    chosen = await asyncio.to_thread(storage_takes.selected_assets, settings, production_id, plan)
    cut = edit.build_cut(plan, assets, selected_assets=chosen, with_rejected=True)
    item = next((i for i in cut.items if i.shot_id == shot_id and not i.still), None)
    return next((a for a in assets if item and a["asset_id"] == item.asset_id), None)


async def choose(
    settings: Any, production_id: str, shot_id: str, choice: str, note: str = ""
) -> dict[str, Any]:
    """Do what the client chose for one shot. The next run films what is to be filmed."""
    production = await _open(settings, production_id)
    plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    shots = [s for scene in plan for s in scene.get("shots") or []]
    shot = next((s for s in shots if str(s["id"]) == shot_id), None)
    if shot is None:
        raise LookupError("shot not found in this production")
    words = note.strip()[: retakes.MAX_NOTE_CHARS]
    patch: dict[str, Any] = {retakes.CLIENT_NOTE: words}
    if choice in {LEAVE_OUT, PUT_BACK}:
        if choice == LEAVE_OUT and not [s for s in shots if s is not shot and not left_out(s)]:
            raise ProductionError("this is the last shot in the film")
        await _save(settings, production_id, shot_id, {**patch, "left_out": choice == LEAVE_OUT})
    else:
        clip = await _clip_of(settings, production_id, plan, shot_id)
        if choice == ACCEPT:
            await _accept(settings, production_id, shot, clip, patch)
        else:
            order = _order(shot, clip, choice, words)
            await _save(settings, production_id, shot_id, {**patch, retakes.RETAKE: order})
            await asyncio.to_thread(
                storage_shots.set_shot_status, settings, production_id, shot_id, "planned"
            )
    await _log(
        settings, production, "clip_choice", {"shot": shot_id, "choice": choice, "notes": words}
    )
    return {"production_id": production_id, "shot_id": shot_id, "choice": choice}


async def _save(settings: Any, production_id: str, shot_id: str, patch: dict[str, Any]) -> None:
    await asyncio.to_thread(
        storage_shots.merge_shot_metadata, settings, production_id, shot_id, patch
    )


async def _accept(
    settings: Any,
    production_id: str,
    shot: dict[str, Any],
    clip: dict[str, Any] | None,
    patch: dict[str, Any],
) -> None:
    """Keep the clip as it is. What the reviewers found stays readable."""
    if clip is None:
        raise ProductionError("this shot has no clip to accept")
    shot_id = str(shot["id"])
    takes = await asyncio.to_thread(storage_takes.list_takes, settings, production_id, shot_id)
    take = next((t for t in takes if t.get("asset_id") == clip["asset_id"]), None)
    if take is None:
        await asyncio.to_thread(
            storage_shots.set_shot_status, settings, production_id, shot_id, "approved"
        )
    else:
        await asyncio.to_thread(
            functools.partial(
                storage_takes.update_take,
                settings,
                production_id,
                take["take_id"],
                status="selected",
            )
        )
    review = (shot.get("metadata") or {}).get("qc") or {}
    accepted = {
        **review,
        "verdict": rules.PASS,
        "accepted": True,
        "asset_id": clip["asset_id"],
        "at": datetime.now(UTC).isoformat(),
    }
    await _save(
        settings,
        production_id,
        shot_id,
        {**patch, "qc": accepted, "qc_feedback": "", retakes.RETAKE: None},
    )


def _order(
    shot: dict[str, Any], clip: dict[str, Any] | None, choice: str, note: str
) -> dict[str, Any]:
    kept = retakes.current(shot) or {}
    if choice == retakes.CHANGE:
        if clip is None:
            raise ProductionError("this shot has no clip to change")
        if not 0 < float(clip.get("duration_s") or 0) <= MAX_REPAIR_S:
            raise ProductionError(
                f"only a clip of up to {MAX_REPAIR_S:g} seconds can be changed; film it again"
            )
        if not (note or kept.get("fix")):
            raise ProductionError("say what should be different in this clip")
    asset_id = str((clip or {}).get("asset_id") or "")
    same = kept.get("asset_id") == asset_id  # what was said about an older clip is over
    fix = retakes.Fix(
        fix=str(kept.get("fix") or "") if same else "",
        why=str(kept.get("why") or "") if same else "",
        keep=str(kept.get("keep") or "") if same else "",
        method=choice,
        wrong=list(kept.get("wrong") or []) if same else [],
        leave_out=list(kept.get("leave_out") or []) if same else [],
    )
    return retakes.order(shot, asset_id, fix, by="client", at=datetime.now(UTC).isoformat())
