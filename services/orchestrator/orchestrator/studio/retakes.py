"""What a new take of a shot has to change, and which clip a shot follows. Pure.

In the first real film every rejected clip was filmed again from words and pictures only, so
the new clip repaired one fault and brought others. A retake is now an order written by
somebody who watched the clip: why it is made, what is wrong, what must stay, the fix, and
whether the clip itself is changed or the shot is filmed again. The order is kept on the shot
(``metadata.retake``), so the person reads it before it is paid for.

Shots in one place that follow each other are a chain. They are filmed in order, and each one
is shown how the one before it ended.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any, Final

from .shots import slug

RETAKE: Final[str] = "retake"  # shot metadata: the order for the next take
CLIENT_NOTE: Final[str] = "client_note"  # shot metadata: what the client asked for here
CHANGE: Final[str] = "change"  # change the clip there is
REFILM: Final[str] = "refilm"  # film the shot again
METHODS: Final[tuple[str, ...]] = (CHANGE, REFILM)
MAX_NOTE_CHARS: Final[int] = 1000
# With this many clips failing at once, and more than half, something is wrong with all of
# them, and a person looks before they are paid for again.
MANY_FAILED: Final[int] = 3


@dataclass(frozen=True, slots=True)
class Fix:
    """What reviewers who saw the clip want of the next take."""

    fix: str = ""
    why: str = ""
    keep: str = ""
    method: str = ""
    wrong: list[str] = field(default_factory=list)
    leave_out: list[str] = field(default_factory=list)
    movement: str = ""  # what moves the wrong way in the clip or over its cuts


def _subject_of(shot: Mapping[str, Any]) -> str:
    words = str(shot.get("description") or "")
    return hashlib.sha256(words.encode()).hexdigest()[:16]


def order(
    shot: Mapping[str, Any], asset_id: str, fix: Fix, *, by: str, at: str = ""
) -> dict[str, Any]:
    """The order as it is kept on the shot."""
    return {
        "asset_id": asset_id,
        "method": fix.method if fix.method in METHODS else REFILM,
        "why": fix.why,
        "wrong": fix.wrong,
        "keep": fix.keep,
        "fix": fix.fix,
        "leave_out": fix.leave_out,
        "by": by,
        "at": at,
        "for": _subject_of(shot),
    }


def current(shot: Mapping[str, Any]) -> dict[str, Any] | None:
    """The shot's order; None without one, or when the shot was rewritten since."""
    kept = (shot.get("metadata") or {}).get(RETAKE)
    if not isinstance(kept, dict) or kept.get("for") != _subject_of(shot):
        return None
    return kept


def method_for(wanted: str, clip: Mapping[str, Any] | None, *, longest_s: float) -> str:
    """Change the clip only when it can be, and not when changing it has just failed."""
    if wanted != CHANGE or clip is None:
        return REFILM
    if (clip.get("metadata") or {}).get("repair_of"):
        return REFILM
    return CHANGE if 0 < float(clip.get("duration_s") or 0) <= longest_s else REFILM


def _sentence(text: str) -> str:
    return " ".join(str(text).split()).rstrip(".")


def change_prompt(kept: Mapping[str, Any], client: Sequence[str] = ()) -> str:
    """Short, because long orders make the video model change more than was asked."""
    wrong = "; ".join(_sentence(w) for w in kept.get("wrong") or [])
    parts = [_sentence(kept.get("fix") or "") or f"Repair this: {wrong}"]
    parts += [f"The client asks: {_sentence(note)}" for note in client]
    if keep := _sentence(kept.get("keep") or ""):
        parts.append(f"Keep as it is: {keep}")
    parts.append(
        "Keep everything else the same: the characters, the place, the light, the camera, "
        "the movement and the sound"
    )
    return ". ".join(parts)[:2000] + "."


def client_notes(shot: Mapping[str, Any], film_note: str) -> list[str]:
    own = str((shot.get("metadata") or {}).get(CLIENT_NOTE) or "")
    return [n for note in (film_note, own) if (n := _sentence(note))]


def _place(shot: Mapping[str, Any]) -> str:
    place = str(shot.get("location") or "").strip()
    return slug(place) if place else ""


def follows(plan: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Each shot that goes on in the place of the one before it, with that one's id."""
    shots = [
        (str(shot["id"]), _place(shot) or f"scene:{scene.get('id')}")
        for scene in plan
        for shot in scene.get("shots") or []
        if (shot.get("metadata") or {}).get("left_out") is not True
    ]
    return {after: before for (before, there), (after, here) in pairwise(shots) if here == there}


def chains(
    shots: Sequence[dict[str, Any]], before: Mapping[str, str]
) -> list[list[dict[str, Any]]]:
    """The shots to film, those that go on from each other in one list, in order."""
    found: list[list[dict[str, Any]]] = []
    for shot in shots:
        if found and before.get(str(shot["id"])) == str(found[-1][-1]["id"]):
            found[-1].append(shot)
        else:
            found.append([shot])
    return found


def most_failed(failed: int, reviewed: int) -> bool:
    return failed >= MANY_FAILED and failed * 2 > reviewed
