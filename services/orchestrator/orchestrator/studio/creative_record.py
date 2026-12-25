"""What a person decided about a film, for their own files.

Copyright offices look at what a person contributed to work made with AI. The studio
already saves each of these choices where it is made; this module puts them in order
with their dates and the person's own words. Pure: the route loads the production.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _entry(at: Any, what: str, words: Any = "") -> dict[str, str]:
    return {"at": str(at or ""), "what": what, "words": str(words or "").strip()}


def _decisions(meta: Mapping[str, Any]) -> Iterable[dict[str, str]]:
    producer = meta.get("producer")
    for turn in _dicts(producer.get("chat") if isinstance(producer, dict) else None):
        if turn.get("role") == "user":
            yield _entry(turn.get("at"), "Told the Producer", turn.get("content"))
    for review in _dicts(meta.get("reviews")):
        approved = review.get("decision") == "approve"
        yield _entry(
            review.get("at"),
            "Approved the finished cut" if approved else "Asked for changes to the cut",
            review.get("notes"),
        )
    for review in _dicts(meta.get("act_reviews")):
        approved = review.get("decision") == "approve"
        verb = "Approved" if approved else "Asked for changes to"
        yield _entry(review.get("at"), f"{verb} act {review.get('act')}", review.get("notes"))
    for round_ in _dicts(meta.get("agreed_changes")):
        yield _entry(
            round_.get("at"),
            "Chose these changes from the studio's plan",
            "; ".join(str(x) for x in round_.get("changes") or []),
        )


def build_record(
    production: Mapping[str, Any], scenes: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Every saved decision in order of time, as entries and as one readable text."""
    raw = production.get("metadata")
    meta: Mapping[str, Any] = raw if isinstance(raw, dict) else {}
    entries = list(_decisions(meta))
    if production.get("brief_locked_at"):
        signed_off = meta.get("rights_override")
        note = signed_off.get("note") if isinstance(signed_off, dict) else ""
        entries.append(
            _entry(
                production["brief_locked_at"],
                "Approved the brief and its budget",
                f"Signed off the rights check: {note}" if note else "",
            )
        )
    entries.sort(key=lambda e: e["at"].replace(" ", "T"))
    left_out = [
        str(shot.get("id"))
        for scene in scenes or []
        for shot in _dicts(scene.get("shots"))
        if (shot.get("metadata") or {}).get("left_out") is True
    ]
    return {
        "title": str(production.get("title") or ""),
        "entries": entries,
        "left_out_shots": left_out,
        "text": _as_text(production, entries, left_out),
    }


def _as_text(
    production: Mapping[str, Any], entries: list[dict[str, str]], left_out: list[str]
) -> str:
    raw_brief = production.get("brief")
    brief: dict[str, Any] = raw_brief if isinstance(raw_brief, dict) else {}
    lines = [
        f"Creative record: {production.get('title') or 'Untitled'}",
        "",
        "What a person decided about this film. AI models made the pictures, sound and voices.",
        "Only the newest messages and decisions are kept. This is not legal advice.",
        "",
        "THE BRIEF",
    ]
    for key in ("logline", "synopsis", "tone", "audience"):
        if brief.get(key):
            lines.append(f"{key.capitalize()}: {brief[key]}")
    lines += ["", "DECISIONS"]
    for entry in entries:
        lines.append(f"{entry['at'][:16].replace('T', ' ')}  {entry['what']}")
        lines += [f"    {row}" for row in entry["words"].splitlines()]
    if not entries:
        lines.append("None yet.")
    if left_out:
        lines += ["", f"SHOTS LEFT OUT OF THE FILM: {', '.join(left_out)}"]
    return "\n".join(lines) + "\n"
