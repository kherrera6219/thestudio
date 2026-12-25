"""Rights review: the Legal and Clearances check on briefs, scripts and prompts.

The studio generates everything and avoids real people and protected material.
``brief.screen_brief_for_rights`` is a fast phrase screen; it cannot recognise a
famous person, character, brand or song by name. This module adds a
model-based review whose verdict is recorded against a digest of the exact text
it read, so a later edit invalidates it. Pure: the model call itself lives in
``studio_intake.py``.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any

RIGHTS_FLAG_KINDS = ("real_person", "character", "brand", "lyrics", "footage", "other")

# How the review was made. Only a model review can clear a brief on its own;
# a phrase-only review (no model available) needs an operator's sign-off.
CHECKED_BY_MODEL = "model"
CHECKED_BY_PHRASES = "phrases"

# One model call reads this much. Longer material is read in parts, and each part
# repeats the end of the one before, so a name on the edge is seen whole.
REVIEW_PART_CHARS = 12000
REVIEW_OVERLAP_CHARS = 300


@dataclass(slots=True)
class RightsFlag:
    kind: str
    name: str
    reason: str = ""


@dataclass(slots=True)
class RightsReview:
    digest: str
    checked_by: str
    flags: list[RightsFlag] = field(default_factory=list)
    phrase_flags: list[str] = field(default_factory=list)
    model: str = ""

    @property
    def clear(self) -> bool:
        return self.checked_by == CHECKED_BY_MODEL and not self.flags and not self.phrase_flags

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["clear"] = self.clear
        return data


def text_digest(value: Any) -> str:
    """Stable digest of a brief, script or prompt, so a verdict binds to that exact text."""
    if isinstance(value, str):
        canonical = value
    else:
        canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def brief_review_text(brief: dict[str, Any]) -> str:
    """The parts of a brief a rights review reads, as plain labelled text."""
    parts = [
        f"Title: {brief.get('title', '')}",
        f"Logline: {brief.get('logline', '')}",
        f"Synopsis: {brief.get('synopsis', '')}",
        f"Tone: {brief.get('tone', '')}",
        f"Audience: {brief.get('audience', '')}",
    ]
    for character in brief.get("characters") or []:
        if isinstance(character, dict):
            parts.append(
                f"Character: {character.get('name', '')} - {character.get('description', '')}"
                f" (voice: {character.get('voice', '')})"
            )
    for location in brief.get("locations") or []:
        parts.append(f"Location: {location}")
    return "\n".join(part for part in parts if part.split(":", 1)[1].strip())


def review_parts(text: str) -> list[str]:
    """All of ``text`` in overlapping parts, cut at a line end or a space where there is one."""
    parts: list[str] = []
    start = 0
    while len(text) - start > REVIEW_PART_CHARS:
        end = start + REVIEW_PART_CHARS
        earliest = end - REVIEW_PART_CHARS // 4
        end = max(text.rfind("\n", earliest, end), text.rfind(" ", earliest, end)) + 1 or end
        parts.append(text[start:end])
        start = end - REVIEW_OVERLAP_CHARS
    return [*parts, text[start:]]


def merge_flags(found: list[list[RightsFlag]]) -> list[RightsFlag]:
    """The flags of every part, each name once."""
    merged: dict[tuple[str, str], RightsFlag] = {}
    for flag in (f for flags in found for f in flags):
        merged.setdefault((flag.kind, flag.name.casefold()), flag)
    return list(merged.values())


def parse_model_review(parsed: Any) -> list[RightsFlag] | None:
    """Read the model's JSON verdict. ``None`` means the answer was unusable."""
    if not isinstance(parsed, dict) or not isinstance(parsed.get("flags", []), list):
        return None
    flags: list[RightsFlag] = []
    for raw in parsed.get("flags", []):
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:200]
        if not name:
            continue
        kind = str(raw.get("kind") or "other").strip().lower()
        flags.append(
            RightsFlag(
                kind=kind if kind in RIGHTS_FLAG_KINDS else "other",
                name=name,
                reason=str(raw.get("reason") or "").strip()[:500],
            )
        )
    return flags


def review_from_dict(data: Any) -> RightsReview | None:
    if not isinstance(data, dict) or not data.get("digest"):
        return None
    flags = [
        RightsFlag(**{k: str(f.get(k, "")) for k in ("kind", "name", "reason")})
        for f in data.get("flags") or []
        if isinstance(f, dict)
    ]
    return RightsReview(
        digest=str(data["digest"]),
        checked_by=str(data.get("checked_by") or CHECKED_BY_PHRASES),
        flags=flags,
        phrase_flags=[str(x) for x in data.get("phrase_flags") or []],
        model=str(data.get("model") or ""),
    )


def lock_blockers(
    review: RightsReview | None,
    current_digest: str,
    *,
    override_note: str | None,
) -> list[str]:
    """What stops a brief from locking on rights grounds.

    A clear model review of this exact brief passes. Anything else (no review,
    a stale one, flags, or a phrase-only review) needs an operator's written
    sign-off, which is recorded with the production.
    """
    note = str(override_note or "").strip()
    if review is None:
        return [] if note else ["run the rights review on this brief before locking"]
    if review.digest != current_digest:
        return [] if note else ["the brief changed after its rights review; review it again"]
    if review.clear or note:
        return []
    problems = [f"{flag.kind.replace('_', ' ')}: {flag.name}" for flag in review.flags]
    problems.extend(review.phrase_flags)
    if review.checked_by != CHECKED_BY_MODEL:
        problems.append("the model rights review did not run; sign off to lock anyway")
    return problems
