"""How far a script or a shoot is, for the person who waits for it.

Both are made of AI calls and clips, some of them minutes long, and their number grows with
rewrites, chapters and shots that are filmed again. Each kind of call has a usual length. The share that is done moves a
little while a call runs, as far as its usual length allows, and never goes back: work that
is added later only makes the rest of the way longer.

This is a record of one process, like ``activity``. Nothing depends on it but the page.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from . import activity

PLAN: Final[str] = "studio creative plan"
LOOK: Final[str] = "studio style guide"
AUDIENCE: Final[str] = "studio audience advice"
RESEARCH: Final[str] = "studio research"
PLAN_RIGHTS: Final[str] = "studio creative plan rights review"
CHAPTERS: Final[str] = "studio episode outline"
ACTS: Final[str] = "studio feature outline"
WRITE: Final[str] = "studio script writing"
REVIEW: Final[str] = "studio script review"
FACTS: Final[str] = "studio fact check"
FLOW: Final[str] = "studio flow plan"
SCRIPT_RIGHTS: Final[str] = "studio script rights review"

BRIEF_RIGHTS: Final[str] = "studio rights review"
PRODUCER: Final[str] = "studio producer intake"
ART: Final[str] = "studio art review"
PROMPT_RIGHTS: Final[str] = "studio prompt rights review"
REWORD: Final[str] = "studio prompt rewrite"
QC: Final[str] = "studio creative qc"
CUTS: Final[str] = "studio cut check"
COMPARE: Final[str] = "studio compare notes"
MIX: Final[str] = "studio mix review"
CUT: Final[str] = "studio director review"
SPOT: Final[str] = "studio sound spotting"
FILM_RIGHTS: Final[str] = "studio film rights review"
PANELS: Final[str] = "studio shot panels"
NOTES: Final[str] = "studio change plan"
PICTURE: Final[str] = "image"
CLIP: Final[str] = "video"
VOICE: Final[str] = "voice"
EFFECT: Final[str] = "sfx"
MUSIC: Final[str] = "music"
RENDER: Final[str] = "render"

# Part -> its usual seconds, and what it does in words that fit after "while". The seconds
# are from the first real film. They are shown to people and weigh the parts.
PARTS: Final[dict[str, tuple[float, str]]] = {
    PLAN: (120, "planning the film"),
    LOOK: (20, "choosing the look"),
    AUDIENCE: (15, "thinking about the audience"),
    RESEARCH: (60, "looking up the facts"),
    PLAN_RIGHTS: (70, "checking the plan for real people and brands"),
    CHAPTERS: (60, "outlining the chapters"),
    ACTS: (60, "outlining the acts"),
    WRITE: (60, "writing the script"),
    REVIEW: (40, "reviewing the script"),
    FACTS: (40, "checking the facts in the script"),
    FLOW: (40, "planning how the shots join"),
    SCRIPT_RIGHTS: (15, "checking the script for real people and brands"),
    BRIEF_RIGHTS: (15, "checking the brief for real people and brands"),
    "studio own picture review": (20, "looking at your picture"),
    "studio translation": (30, "translating the lines"),
    "studio publishing advice": (60, "finding titles and hashtags"),
    "studio publishing rights review": (15, "checking the titles for real people and brands"),
    PRODUCER: (25, "thinking about your message"),
    ART: (150, "checking a picture"),
    PROMPT_RIGHTS: (15, "checking what a shot asks for"),
    REWORD: (20, "wording a refused shot anew"),
    QC: (50, "checking a shot"),
    CUTS: (60, "checking how the shots join"),
    COMPARE: (60, "comparing notes on the draft"),
    MIX: (60, "listening to the cut"),
    CUT: (60, "screening the cut"),
    SPOT: (30, "finding the sounds of a shot"),
    FILM_RIGHTS: (40, "looking for logos and real people in the cut"),
    PANELS: (60, "planning the comic panels"),
    NOTES: (60, "working out what your notes change"),
    PICTURE: (30, "making a picture"),
    CLIP: (60, "filming a shot"),
    VOICE: (15, "recording a line"),
    EFFECT: (15, "making the sound of a shot"),
    MUSIC: (60, "composing the music"),
    RENDER: (90, "cutting the film together"),
}
# The writers work one after the other, so what they do is also the step of the job.
_STEPS: Final[frozenset[str]] = frozenset(
    {
        PLAN,
        LOOK,
        AUDIENCE,
        RESEARCH,
        PLAN_RIGHTS,
        CHAPTERS,
        ACTS,
        WRITE,
        REVIEW,
        FACTS,
        FLOW,
        SCRIPT_RIGHTS,
    }
)
# What each shot takes once its pictures are there, and what follows the last one.
SHOT: Final[tuple[str, ...]] = (PROMPT_RIGHTS, CLIP, QC)
AFTER_THE_SHOTS: Final[tuple[str, ...]] = (RENDER, MIX, CUT, FILM_RIGHTS)
REWRITING: Final[str] = "rewriting the script on the editor's notes"

clock: Callable[[], float] = time.monotonic


@dataclass(slots=True)
class _Way:
    """The way of one job. ``left`` is in usual seconds, without what is done."""

    done: float = 0.0
    left: float = 0.0
    rewriting: bool = False
    # Running calls: when each began, and its usual seconds.
    open: dict[object, tuple[float, float]] = field(default_factory=dict)
    since: str = ""
    # The most that was ever said.
    shown: float = 0.0

    def share(self) -> float:
        now = clock()
        moved = sum(
            usual * 0.9 * (1 - math.exp(-(now - began) / usual))
            for began, usual in self.open.values()
        )
        share = self.done + (1 - self.done) * moved / max(self.left, moved, 1.0)
        self.shown = max(self.shown, share)
        return self.shown

    def finish(self, usual: float) -> None:
        """A call is over. One that nobody expected does not count."""
        self.share()
        if self.left > usual:
            self.done += (1 - self.done) * usual / self.left
            self.left -= usual


_lock = threading.Lock()
_ways: dict[str, _Way] = {}


@contextmanager
def measured(*parts: str) -> Iterator[None]:
    """Measure the current production's job, which is expected to make these calls."""
    pid = activity.current_production.get()
    with _lock:
        _ways[pid] = _Way(left=sum(PARTS[part][0] for part in parts))
    try:
        yield
    finally:
        with _lock:
            _ways.pop(pid, None)


def expect(*parts: str, rewriting: bool = False) -> None:
    """There is more to do than was known at the start."""
    with _lock:
        if way := _ways.get(activity.current_production.get()):
            way.left += sum(PARTS[part][0] for part in parts)
            way.rewriting = way.rewriting or rewriting


def usual_s(name: str) -> float | None:
    """How long a part usually takes; None for one that is not known."""
    return PARTS[name][0] if name in PARTS else None


def words_for(name: str) -> str:
    """What to say of a part by itself; "" when the step of the job says it."""
    return "" if name in _STEPS or name not in PARTS else PARTS[name][1]


@contextmanager
def part(call_context: str) -> Iterator[None]:
    """One call, clip or render, when it is part of a measured job."""
    pid = activity.current_production.get()
    usual, words = PARTS.get(call_context, (0.0, ""))
    with _lock:
        way = _ways.get(pid) if words else None
        if way is not None:
            key = object()
            way.open[key] = (clock(), usual)
            way.since = datetime.now(UTC).isoformat()
            if way.rewriting and call_context == WRITE:
                words = REWRITING
    if way is None:
        yield
        return
    try:
        with activity.saying(words if call_context in _STEPS else ""):
            yield
    finally:
        with _lock:
            way.open.pop(key, None)
            way.finish(usual)


def of(production_id: str) -> dict[str, Any] | None:
    """``percent`` done and ``since`` when the newest call runs; None when nothing is measured."""
    with _lock:
        way = _ways.get(production_id)
        if way is None:
            return None
        # The end is said by the job itself.
        return {"percent": min(99, int(way.share() * 100)), "since": way.since or None}
