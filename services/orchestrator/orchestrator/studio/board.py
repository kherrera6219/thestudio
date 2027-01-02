"""The storyboard as a person edits it: what may change on a planned shot. Pure."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from . import comic
from .changes import SPEECH_SLACK, TEXT_FIELDS
from .cost import MAX_PANELS, MIN_PANELS
from .production_records import ProductionError, clean_text
from .script import MAX_SHOT_S, MIN_SHOT_S, WORDS_PER_SECOND

EDITABLE: Final[tuple[str, ...]] = (*TEXT_FIELDS, "duration_s", *comic.KEYS)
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
        # A shot planned shorter, in an older film, may stay as it is.
        if seconds != float(shot.get("duration_s") or 0):
            if not MIN_SHOT_S <= seconds <= MAX_SHOT_S:
                raise ProductionError(
                    f"a shot is filmed at {MIN_SHOT_S:g} to {MAX_SHOT_S:g} seconds. "
                    "Trim the finished clip to make it shorter"
                )
            changed["duration_s"] = seconds
    changed |= _changed_panels(shot.get("metadata") or {}, fields)
    after = {**shot, **changed}
    if {*_SPOKEN, "duration_s"} & set(changed):
        _check_speech(after)
    return changed


def _changed_panels(meta: Mapping[str, Any], fields: Mapping[str, Any]) -> dict[str, Any]:
    """The same for the strip and its notes. No panel text at all has the panels planned anew."""
    changed: dict[str, Any] = {}
    if fields.get("panels") is not None:
        # A panel without words is taken out.
        texts = (clean_text(p, comic.MAX_PANEL_CHARS) for p in fields["panels"])
        panels = [text for text in texts if text]
        if panels and not MIN_PANELS <= len(panels) <= MAX_PANELS:
            raise ProductionError(
                f"a shot has {MIN_PANELS} to {MAX_PANELS} panels, or none to have them planned anew"
            )
        if panels != (meta.get("panels") or []):
            changed["panels"] = panels
    for key in comic.NOTE_KEYS:
        if fields.get(key) is not None:
            text = clean_text(fields[key], comic.MAX_NOTE_CHARS)
            if text != str(meta.get(key) or ""):
                changed[key] = text
    matters = fields.get("setting_matters")
    if matters is not None and matters != bool(meta.get("setting_matters")):
        changed["setting_matters"] = matters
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
    texts = [str(changed[key]) for key in (*TEXT_FIELDS, *comic.NOTE_KEYS) if changed.get(key)]
    return "\n".join([*texts, *(changed.get("panels") or [])])
