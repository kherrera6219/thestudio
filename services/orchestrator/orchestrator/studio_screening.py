"""studio_screening.py: the decisions on a finished cut, and on each act of a feature."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from . import sample_mode, storage_assets, storage_audit
from . import storage_productions as sp
from .studio import edit, feature, provenance
from .studio.production_records import ProductionError


def _require_publishable(settings: Any, production_id: str) -> dict[str, Any]:
    """Approval needs the newest master of every platform to carry its provenance and AI label.

    Gives the fingerprint of each one, for the activity log.
    """
    newest: dict[str, dict[str, Any]] = {}
    for master in storage_assets.list_assets(settings, production_id, kind="master", limit=None):
        current = newest.get(master.get("role") or "")
        if current is None or str(master.get("created_at")) > str(current.get("created_at")):
            newest[master.get("role") or ""] = master
    if not newest:
        raise ProductionError("there is no master to approve")
    for role, master in newest.items():
        problems = provenance.check_master(master)
        if problems:
            raise ProductionError(
                f"the {role} master is not ready to publish: {'; '.join(problems)}"
            )
    return {role: master.get("content_digest") for role, master in newest.items()}


def record_review(
    settings: Any,
    production_id: str,
    *,
    decision: str,
    notes: str = "",
    master_asset_id: str | None = None,
) -> dict[str, Any]:
    """Approve the cut (delivered) or send it back with notes (in_production)."""
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    try:
        target = edit.review_decision(production["status"], decision)
    except ValueError as exc:
        raise ProductionError(str(exc)) from exc
    masters: dict[str, Any] = {}
    if decision == "approve":
        sample_mode.check_delivery(production.get("metadata"))
        masters = _require_publishable(settings, production_id)
        _require_acts_approved(settings, production)
    clean_notes = str(notes or "").strip()[:4000]
    if decision == "changes" and not clean_notes:
        raise ProductionError("notes are required to send a cut back")
    entry = {
        "decision": decision,
        "notes": clean_notes,
        "reviewer": storage_audit.acting_as(),
        "master_asset_id": master_asset_id,
        "at": datetime.now(UTC).isoformat(),
    }
    history = list((production.get("metadata") or {}).get("reviews") or [])
    history.append(entry)
    approved = decision == "approve"
    spent, cap = production.get("cost_actual_usd"), production.get("cost_cap_usd")
    said = (
        {"spent_usd": spent, "cap_usd": cap, "masters": masters}
        if approved
        else {"notes": clean_notes}
    )
    return sp.update_production(
        settings,
        production_id,
        status=target,
        metadata={"reviews": history[-50:]},
        decision=sp.Decision(
            sp.FILM_APPROVED if approved else "changes_requested",
            production["status"],
            {**said, "master_asset_id": master_asset_id},
        ),
    )


def act_screenings(settings: Any, production: dict[str, Any]) -> list[dict[str, Any]]:
    """Each act's newest master and the decision on it."""
    masters = storage_assets.list_assets(
        settings, production["production_id"], kind="master", limit=None
    )
    reviews = list((production.get("metadata") or {}).get("act_reviews") or [])
    return feature.screening_state(masters, reviews)


def _require_acts_approved(settings: Any, production: dict[str, Any]) -> None:
    """A feature is approved only once every act's newest master has been approved."""
    state = act_screenings(settings, production)
    waiting = feature.unapproved_acts(state)
    if waiting:
        raise ProductionError(
            "screen and approve every act first; waiting on act " + ", ".join(map(str, waiting))
        )


def record_act_review(
    settings: Any,
    production_id: str,
    act: int,
    *,
    decision: str,
    notes: str = "",
) -> dict[str, Any]:
    """Screen one act: approve its newest master, or send the film back with notes on it.

    Approving an act keeps the production in review; notes on an act send the
    production back to the shoot, as notes on the whole cut do.
    """
    production = sp.get_production(settings, production_id)
    if production is None:
        raise LookupError("production not found")
    if production["status"] != "in_review":
        raise ProductionError("acts are screened while the cut is in review")
    state = {s["act"]: s for s in act_screenings(settings, production)}
    if act not in state:
        raise LookupError(f"act {act} has no master")
    clean_notes = str(notes or "").strip()[:4000]
    if decision == "changes" and not clean_notes:
        raise ProductionError("notes are required to send an act back")
    try:
        target = edit.review_decision(production["status"], decision)
    except ValueError as exc:
        raise ProductionError(str(exc)) from exc
    entry = {
        "act": act,
        "decision": decision,
        "notes": clean_notes,
        "reviewer": storage_audit.acting_as(),
        "master_asset_id": state[act]["master_asset_id"],
        "at": datetime.now(UTC).isoformat(),
    }
    history = list((production.get("metadata") or {}).get("act_reviews") or [])
    history.append(entry)
    updated = sp.update_production(
        settings,
        production_id,
        status=target if decision == "changes" else None,
        metadata={"act_reviews": history[-200:]},
        decision=sp.Decision(
            "act_changes_requested" if decision == "changes" else "act_approved",
            production["status"],
            {k: entry[k] for k in ("act", "notes", "master_asset_id")},
        ),
    )
    return {**updated, "acts": act_screenings(settings, updated)}
