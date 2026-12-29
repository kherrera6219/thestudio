"""The storyboard as a person edits it: what may change on a planned shot. Pure."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from .changes import SPEECH_SLACK, TEXT_FIELDS
from .production_records import ProductionError, clean_text
from .script import MAX_SHOT_S, SHORTEST_EDIT_S, WORDS_PER_SECOND

EDITABLE: Final[tuple[str, ...]] = (*TEXT_FIELDS, "duration_s")
_SPOKEN: Final[tuple[str, ...]] = ("dialogue", "narration")


def checked_edit(shot: Mapping[str, Any], fields: Mapping[str, Any]) -> dict[str, Any]:
    """What ``fields`` really change on ``shot``. Raises when the shot could not be filmed so."""
    changed: dict[str, Any] = {}
    for key, limit in TEXT_FIELDS.items():
        if fields.get(key) is None:
            continue
        text = clean_text(fields[key], limit)
        if text != str(shot.get(key) or ""):
            changed[key] = text
    if changed.get("description") == "":
        raise ProductionError("a shot needs a description of what we see")
    if fields.get("duration_s") is not None:
        seconds = round(float(fields["duration_s"]), 3)
        if not SHORTEST_EDIT_S <= seconds <= MAX_SHOT_S:
            raise ProductionError(f"a shot lasts {SHORTEST_EDIT_S:g} to {MAX_SHOT_S:g} seconds")
        if seconds != float(shot.get("duration_s") or 0):
            changed["duration_s"] = seconds
    after = {**shot, **changed}
    if {*_SPOKEN, "duration_s"} & set(changed):
        _check_speech(after)
    return changed


def _check_speech(shot: Mapping[str, Any]) -> None:
    seconds = float(shot.get("duration_s") or 0)
    most = int(seconds * WORDS_PER_SECOND * SPEECH_SLACK)
    for key in _SPOKEN:
        words = len(str(shot.get(key) or "").split())
        if words > most:
            raise ProductionError(
                f"the {key} has {words} words; about {most} can be said in {seconds:g} seconds. "
                "Shorten it or make the shot longer"
            )


def new_words(changed: Mapping[str, Any]) -> str:
    """The new text of an edit, for Legal."""
    return "\n".join(str(changed[key]) for key in TEXT_FIELDS if changed.get(key))
