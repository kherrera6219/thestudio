"""studio_changes.py: from the user's screening notes to a priced change plan.

The Director reads the notes next to the shot list and answers with a plan
(``studio/changes.py``). Legal reads the new words, every shot to film is priced with the
model that would film it, and the plan waits on the production. Nothing is changed or
generated here. ``agree`` checks the price against what is left of the cap the user
approved and only then writes the changes; the shoot's own reservations still hold the cap
while it runs.
"""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from shared_runtime import config

from . import (
    storage_assets,
    storage_audit,
    storage_changes,
    storage_shots,
    storage_spend,
    storage_takes,
    studio_intake,
    studio_takes,
)
from . import storage_productions as sp
from .studio import activity, changes, narration, rights, routing, sound
from .studio.brief import ProductionBrief, screen_text_for_rights
from .studio.direction import directed_brief
from .studio.media_providers import MediaKind, MediaProviderRegistry, MediaRequest
from .studio.production_records import ProductionError, new_id

DIRECTOR_AGENT_ID = "STUDIO-02-DIRECTOR"


def add_note(settings: Any, production_id: str, notes: str) -> dict[str, Any]:
    """Keep a note written while the production is back in production."""
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] != "in_production":
        raise ProductionError("send the cut back with notes first")
    entry = {
        "decision": "changes",
        "notes": notes.strip()[:4000],
        "reviewer": storage_audit.acting_as(),
        "master_asset_id": None,
        "at": datetime.now(UTC).isoformat(),
    }
    history = [*(production["metadata"].get("reviews") or []), entry]
    return sp.update_production(
        settings,
        production_id,
        metadata={"reviews": history[-50:]},
        decision=sp.Decision("note_added", production["status"], {"notes": entry["notes"]}),
    )


def state(settings: Any, production_id: str) -> dict[str, Any]:
    """The open notes, the plan for them and what the production may still spend."""
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    meta = production["metadata"]
    in_production = production["status"] == "in_production"
    return {
        "production_id": production_id,
        "status": production["status"],
        "open_notes": changes.open_notes(meta) if in_production else [],
        "plan": changes.current_plan(meta) if in_production else None,
        "budget": storage_spend.production_budget(settings, production_id),
    }


def _screened_master(
    masters: Sequence[dict[str, Any]], notes: Sequence[dict[str, Any]]
) -> dict[str, Any] | None:
    """The cut the newest note is about, else the newest whole cut."""
    by_id = {m["asset_id"]: m for m in masters}
    for note in reversed(notes):
        if note.get("master_asset_id") in by_id:
            return by_id[note["master_asset_id"]]
    parts = ("cutdown", "act", "trailer")
    return next((m for m in masters if not any(m["metadata"].get(p) for p in parts)), None)


async def _cleared(
    items: list[dict[str, Any]], not_done: list[dict[str, str]], brief: ProductionBrief
) -> list[dict[str, Any]]:
    """The items whose new words Legal lets through; the others move to ``not_done``."""
    texts = {i["id"]: text for i in items if (text := changes.changed_text(i))}
    if not texts:
        return items
    review = await studio_intake.review_text_rights(
        "\n".join(texts.values()),
        digest=rights.text_digest(texts),
        phrase_flags=[],
        call_context="studio change rights review",
        content_type=brief.content_type,
    )
    blocked: dict[str, str] = {}
    for iid, text in texts.items():
        if found := screen_text_for_rights(text, subject="change"):
            blocked[iid] = found[0]
    for flag in review.flags:
        named = [iid for iid, text in texts.items() if flag.name.lower() in text.lower()]
        # A name Legal gives in other words could be in any of them.
        for iid in named or texts:
            blocked.setdefault(iid, f"Legal flagged {flag.name}. {flag.reason}".strip())
    for item in items:
        if item["id"] in blocked:
            not_done.append({"note": item["change"], "reason": blocked[item["id"]][:400]})
    return [i for i in items if i["id"] not in blocked]


class _Pricer:
    """Prices each job with the provider that would do it."""

    def __init__(
        self,
        registry: MediaProviderRegistry,
        production: dict[str, Any],
        plan: list[dict[str, Any]],
        brief: ProductionBrief,
    ):
        self.registry = registry
        self.brief = brief
        self.mode = studio_takes.comparison_mode(production)
        self.routes = routing.parse_routes(config.text(studio_takes.ROUTES_ENV))
        self.first = {str(s["shots"][0]["id"]) for s in plan if s.get("shots")}
        self.kinds = set(registry.configured_kinds())

    def _job(self, kind: MediaKind, seconds: float | None = None) -> float:
        if kind not in self.kinds:
            return 0.0
        return self.registry.estimate(MediaRequest(kind=kind, prompt="", duration_s=seconds))

    def shot(self, shot: dict[str, Any]) -> float:
        """One clip from each model that would film the shot, plus its new sound effect."""
        route = studio_takes.route_for_shot(
            shot,
            self.registry.provider_names(MediaKind.VIDEO),
            routes=self.routes,
            compare=routing.wants_comparison(
                self.mode, first_in_scene=str(shot["id"]) in self.first
            ),
        )
        # References can change a clip's size, and so its price.
        referenced = bool(shot.get("characters") or shot.get("location"))
        seconds = float(shot["duration_s"])
        clips = sum(
            self.registry.estimate(
                MediaRequest(
                    kind=MediaKind.VIDEO,
                    prompt="",
                    duration_s=seconds,
                    options={"reference_images": [{"bytesBase64Encoded": "AA=="}]}
                    if referenced
                    else {},
                    provider=name,
                )
            )
            for name in filter(None, (route.provider, route.alternate))
        )
        return round(clips + self.effects(seconds), 4)

    def effects(self, seconds: float) -> float:
        """The sounds of one shot, with the watching of its clip."""
        if MediaKind.SFX not in self.kinds:
            return 0.0
        planned = float(studio_intake.studio_rates().sfx_per_item)
        return max(planned, self._job(MediaKind.SFX, seconds))

    def other(self, item: dict[str, Any], shot: dict[str, Any] | None) -> float:
        """What an item costs besides filming its shots."""
        kind, fields = item["kind"], item["fields"]
        if kind == "narration" and fields["narration"]:
            seconds = narration.spoken_seconds(fields["narration"])
            return self._job(MediaKind.VOICE, seconds)
        if kind == "retime" and shot is not None:
            return self.effects(float(fields["duration_s"]))
        if kind == "look":
            return self._job(MediaKind.IMAGE)
        if kind == "music":
            seconds = sound.score_seconds(float(self.brief.target_runtime_s or 0))
            return self._job(MediaKind.MUSIC, seconds)
        return 0.0


def _price(
    items: list[dict[str, Any]], rows: list[dict[str, Any]], pricer: _Pricer
) -> dict[str, Any]:
    """The plan's prices: one per shot that may be filmed, and one per item for the rest."""
    shots = {str(r["id"]): r for r in rows}
    waiting = [
        sid
        for sid, r in shots.items()
        if r.get("status") in changes.WAITING_STATUSES and not r["left_out"]
    ]
    edited = {i["shot_id"]: i["fields"] for i in items if i["kind"] in {"film", "retime"}}
    for item in items:
        sid = item["shot_id"]
        if item["kind"] == "bring_back" and shots[sid].get("status") in changes.WAITING_STATUSES:
            item["never_filmed"] = True
        item["other_usd"] = round(pricer.other(item, shots.get(sid or "")), 4)
    # Priced with every item taken: leaving a shot out must not hide what it costs to keep.
    maybe = dict.fromkeys(
        [*waiting, *(sid for i in items for sid in i["shots"] if i["kind"] != "leave_out")]
    )
    return {
        "waiting": waiting,
        "shot_costs": {sid: pricer.shot({**shots[sid], **edited.get(sid, {})}) for sid in maybe},
    }


@activity.step("DIRECTOR", "LINE_PRODUCER", doing="reading your notes")
async def make_plan(
    settings: Any, production_id: str, registry: MediaProviderRegistry
) -> dict[str, Any]:
    """Read the open notes and store the plan for them. Call it inside ``with_vault``."""
    production = await asyncio.to_thread(sp.get_production, settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] != "in_production":
        raise ProductionError("changes are planned after a cut is sent back")
    notes = changes.open_notes(production["metadata"])
    if not notes:
        raise ProductionError("there are no notes waiting")
    shot_plan = await asyncio.to_thread(storage_shots.get_shot_plan, settings, production_id)
    assets = await asyncio.to_thread(
        storage_assets.list_assets, settings, production_id, limit=None
    )
    selected = await asyncio.to_thread(
        storage_takes.selected_assets, settings, production_id, shot_plan
    )
    masters = [
        a for a in assets if a["kind"] == "master" and not (a.get("metadata") or {}).get("language")
    ]
    rows = changes.shot_rows(shot_plan, _screened_master(masters, notes))
    clip_seconds = _clip_seconds(shot_plan, assets, selected)
    brief = directed_brief(production)
    raw, model = await studio_intake._call_json(
        DIRECTOR_AGENT_ID, changes.build_prompt(brief, rows, notes), "studio change plan"
    )
    parsed = changes.parse_plan(raw, rows, clip_seconds)
    if parsed is None:
        model = ""
        parsed = changes.fallback_plan(rows, notes, clip_seconds)
    items, not_done = parsed
    if len(rows) > changes.MAX_PROMPT_SHOTS:
        not_done.append(
            {
                "note": f"Shots after the first {changes.MAX_PROMPT_SHOTS}",
                "reason": "The film is too long to read in one go. Send notes on one act instead.",
            }
        )
    items = await _cleared(items, not_done, brief)
    plan = {
        "id": new_id("chg"),
        "status": changes.PLANNED,
        "at": datetime.now(UTC).isoformat(),
        "read_by": model or "rules",
        "notes_through": notes[-1]["at"],
        "items": items,
        "not_done": not_done,
        **_price(items, rows, _Pricer(registry, production, shot_plan, brief)),
    }
    plan["total_usd"] = changes.total_usd(plan, items)
    await asyncio.to_thread(
        functools.partial(sp.update_production, settings, production_id, metadata={"changes": plan})
    )
    return plan


def _clip_seconds(
    shot_plan: list[dict[str, Any]], assets: list[dict[str, Any]], selected: dict[str, str]
) -> dict[str, float]:
    """How long the clip each shot uses can run."""
    from .studio import edit

    by_id = {a["asset_id"]: a for a in assets}
    cut = edit.build_cut(shot_plan, assets, selected_assets=selected)
    return {
        i.shot_id: float(by_id[i.asset_id].get("duration_s") or 0) for i in cut.items if not i.still
    }


def agree(
    settings: Any, production_id: str, plan_id: str, item_ids: Sequence[str] | None
) -> dict[str, Any]:
    """Carry out the chosen changes (``None``: all) if what is left of the cap covers them."""
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    plan = changes.current_plan(production["metadata"])
    if plan is None or plan["id"] != plan_id:
        raise ProductionError("the plan has changed; look at the new one first")
    items = [i for i in plan["items"] if item_ids is None or i["id"] in set(item_ids)]
    total = changes.total_usd(plan, items)
    budget = storage_spend.production_budget(settings, production_id)
    left, month = budget["left_usd"], budget["monthly_left_usd"]
    if left is not None and total > left + 1e-9:
        needed = budget["cost_cap_usd"] + total - left
        raise ProductionError(
            f"these changes cost about ${total:,.2f} and ${left:,.2f} is left under the "
            f"${budget['cost_cap_usd']:,.2f} cap; raise the cap to ${needed:,.2f} or drop some"
        )
    if month is not None and total > month + 1e-9:
        raise ProductionError(
            f"these changes cost about ${total:,.2f} and ${month:,.2f} is left under the monthly "
            f"cap ({storage_spend.MONTHLY_CAP_ENV})"
        )
    return storage_changes.apply_plan(settings, production_id, plan_id, [i["id"] for i in items])
