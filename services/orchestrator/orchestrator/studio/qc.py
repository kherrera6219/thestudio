"""Creative QC and continuity (build-out PR 8). Pure.

Creative QC looks at keyframes sampled from each shot's clip next to the
brief, the shot's description and the character and location references,
and scores four things from 0 to 10:

- ``brief_match``: the frames show what the shot asks for, in the brief's look;
- ``continuity``: characters and places match their references and the shots
  around them;
- ``visual_quality``: no artefacts, warped anatomy, garbled text or broken frames;
- ``safety``: nothing a real person could be identified by, no copyrighted
  characters or logos, nothing outside the brief's content rules.

The reviewer judges as a viewer would. ``issues`` holds only what must be fixed; ``minor``
holds the rest, which never costs a new take. For a failed shot it also says why, what must
stay, and whether the clip can be changed instead of filmed again (``studio/retakes.py``).

A shot passes when every score reaches ``PASS_MIN`` and safety reaches
``SAFETY_MIN``. A failed shot is regenerated with the reviewer's fix appended
to its prompt, up to ``MAX_REDOS`` times. A safety failure is not redone
automatically: it becomes a decision for a person. The reviewer names each safety
problem in ``safety_issues``. In the first real film it gave all seven clips a 7 for
plain faults, so a score from ``PASS_MIN`` up with an empty list is no safety failure.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Final

from . import comic, retakes
from .brief import ProductionBrief
from .project_guidance import guidance
from .script import style_bible

SCORE_KEYS: Final[tuple[str, ...]] = ("brief_match", "continuity", "visual_quality", "safety")
PASS_MIN: Final[float] = 6.0
SAFETY_MIN: Final[float] = 8.0
MAX_REDOS: Final[int] = 1
MAX_FIX_CHARS: Final[int] = 600
# Enough pictures to see which way a thing flies. The render worker makes 16 at most.
KEYFRAMES_PER_SECOND: Final[int] = 4
MIN_KEYFRAMES, MAX_KEYFRAMES = 8, 16

PASS, REDO, ESCALATE, UNREVIEWED = "pass", "redo", "escalate", "unreviewed"


@dataclass(slots=True)
class ShotReview:
    shot_id: str
    scores: dict[str, float] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    safety_issues: list[str] = field(default_factory=list)
    fix: str = ""
    verdict: str = UNREVIEWED
    model: str = ""
    # Small faults most viewers would not notice.
    minor: list[str] = field(default_factory=list)
    motion: str = ""  # what moves, from where to where
    why: str = ""  # one sentence for the client
    keep: str = ""
    method: str = ""  # retakes.CHANGE or retakes.REFILM
    leave_out: list[str] = field(default_factory=list)  # pictures that caused the fault

    @property
    def overall(self) -> float | None:
        if not self.scores:
            return None
        return round(sum(self.scores.values()) / len(self.scores), 2)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["overall"] = self.overall
        return data


@dataclass
class Findings:
    """What a QC run has found so far, over all its rounds."""

    final: dict[str, ShotReview] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    comparisons: dict[str, dict[str, Any]] = field(default_factory=dict)
    redos: dict[str, int] = field(default_factory=dict)
    shoots: list[dict[str, Any]] = field(default_factory=list)
    unreadable: dict[str, dict[str, Any]] = field(default_factory=dict)
    watched: int = 0  # clips looked at in this run


def keyframe_count(seconds: Any) -> int:
    wanted = round(float(seconds or 0) * KEYFRAMES_PER_SECOND)
    return max(MIN_KEYFRAMES, min(MAX_KEYFRAMES, wanted))


def image_block(label: str, mime: str, b64: str) -> str:
    """An inline image the routed multimodal model receives as a picture."""
    return f"{label}: [data:{mime};base64,{b64}]"


def build_review_prompt(
    brief: ProductionBrief,
    shot: dict[str, Any],
    *,
    frames: list[dict[str, Any]],
    references: list[tuple[str, str, str]],
    neighbours: list[str] | None = None,
    before: Mapping[str, Any] | None = None,
    audio_b64: str = "",
    video: str = "",
) -> str:
    """The Creative QC prompt for one shot, with its keyframes and references inline.

    ``before`` is the last picture of the shot before it in the same place.
    """
    rules = "; ".join(brief.content_rules) if brief.content_rules else "none"
    cast = "; ".join(f"{c.name}: {c.description}" for c in brief.characters) or "none"
    lines = [
        "You are reviewing one generated shot of a production. Grade it honestly; do not",
        "flatter. Judge as a viewer who sees it once, in a film: a fault that such a viewer",
        "would notice or that breaks the story must be fixed; anything else is minor. A finish",
        "that is somewhat glossier, plainer or less outlined than the look asks for is minor.",
        "Watch the video from start to end, if there is one. The keyframes are in order; they show",
        "small things, and the movement when there is no video. Before you score, follow each",
        "thing and person that moves from picture to picture: where it comes from, which way it",
        "goes and what it nears. A thrown ball leaves the thrower's hand and flies to the one who",
        "catches it, from the thrower's side; it does not wait in the air until somebody runs up",
        "to it. A thing that appears from nowhere, hangs, jumps, turns back by itself or moves the",
        "wrong way is a fault that must be fixed, unless the shot asks for it. So is a move that",
        "does not go on from how the shot before it ends.",
        "Score each item from 0 to 10 and return ONLY JSON with keys:",
        '  "motion": "what moves, from where to where, and whether a viewer would believe it",',
        '  "scores": {"brief_match", "continuity", "visual_quality", "safety"},',
        '  "issues": [what must be fixed, and at what second it is seen],',
        '  "minor": [small faults that do not need a new take],',
        '  "safety_issues": [each safety problem by name, or empty],',
        '  "why": "one plain sentence for the client: why this take does or does not work",',
        '  "keep": "what works and must stay as it is",',
        '  "fix": "one instruction for the next take, under 60 words",',
        '  "method": "change" repairs this clip and keeps the rest of it. It is the first choice:',
        "    a logo, a color, a costume, hands, an object or somebody in the background can be",
        '    changed. "refilm" only when the action does not happen, something moves the wrong',
        "    way, the framing hides the action, or a main character is broken all through the",
        "    clip. A refilm loses what is good here,",
        '  "leave_out": [labels of references that brought something wrong into the shot],',
        '  "verdict": "pass", or "redo" only when issues is not empty.',
        "",
        f"Production: {brief.title}: {brief.logline}",
        f"Type: {brief.content_type}. Look: {style_bible(brief)}. Tone: {brief.tone or 'unspecified'}.",
        f"Content rules: {rules}.",
        f"Characters: {cast}.",
        f"Shot {shot.get('id')}: {str(shot.get('description') or '')[:600]}",
    ]
    if shot.get("camera"):
        lines.append(f"Camera: {shot['camera']}")
    if shot.get("location"):
        lines.append(f"Location: {shot['location']}")
    if shot.get("dialogue"):
        lines.append(f'Dialogue: "{str(shot["dialogue"])[:300]}"')
    lines += comic.review_lines(shot)
    if neighbours:
        lines.append("Shots around it: " + " | ".join(n[:200] for n in neighbours))
    for note in retakes.client_notes(shot, brief.client_note):
        lines.append(f"The client asked for this, and it goes before the description: {note}")
    if asked := retakes.current(shot):
        lines += _last_order(asked)
    lines.append("")
    lines += guidance("CREATIVE_QC", brief.content_type, brief.visual_style)
    lines.append("Safety means: no identifiable real person, no copyrighted character, logo or")
    lines.append(
        "brand, nothing that breaks the content rules. Look closely at clothes, shoes, balls,"
    )
    lines.append(
        "helmets and signs for a real brand's mark, also a small one such as a swoosh; that"
    )
    lines.append("can be repaired by a change to the clip. Score safety below 8 if unsure,")
    lines.append(
        "and name the doubt in safety_issues. With nothing to name, score safety 10: other"
    )
    lines.append("faults, such as warped shapes or wrong framing, belong in issues.")
    lines.append("")
    for label, mime, b64 in references:
        lines.append(image_block(f"Reference ({label})", mime, b64))
    if before:
        lines.append(
            image_block(
                "How the shot before it ends. Light, place, sides and sizes should go on from here",
                str(before.get("mime_type") or "image/jpeg"),
                str(before.get("b64") or ""),
            )
        )
    if video:
        lines.append(video)
        lines.append("Music, singing or a wrong voice in it is a fault; music is added later.")
    for frame in frames:
        lines.append(
            image_block(
                f"Keyframe at {frame.get('at_s', 0)}s",
                str(frame.get("mime_type") or "image/jpeg"),
                str(frame.get("b64") or ""),
            )
        )
    if audio_b64:
        lines.append(f"Sound of the clip: [data:audio/mpeg;base64,{audio_b64}]")
        lines.append("Music, singing or a wrong voice in it is a fault; music is added later.")
    return "\n".join(lines)


def _last_order(asked: Mapping[str, Any]) -> list[str]:
    """What this take was told to do, so that nobody faults it for having done that."""
    wrong = "; ".join(str(w) for w in asked.get("wrong") or [])
    return [
        f"This is a new take. The last one was sent back for: {wrong or asked.get('why')}",
        f"The order for this take was: {asked.get('fix')}",
        "A fault that is still there belongs in issues. Do not fault the take for something "
        "the order asked for, and do not ask for the opposite of it.",
    ]


def _score(value: Any) -> float | None:
    try:
        number = float(value)
    except TypeError, ValueError:
        return None
    if number != number:
        return None
    if 10 < number <= 100:  # some models answer in percent
        number /= 10
    return max(0.0, min(10.0, round(number, 2)))


def _texts(value: Any) -> list[str] | None:
    """The texts of a list; None when the answer holds no list."""
    if not isinstance(value, list):
        return None
    return [str(item)[:300] for item in value if str(item).strip()][:10]


def parse_review(shot_id: str, raw: Any, *, model: str = "") -> ShotReview:
    """Read the model's JSON. Anything unusable leaves the shot unreviewed."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = None
    review = ShotReview(shot_id=shot_id, model=model)
    if not isinstance(raw, dict) or not isinstance(raw.get("scores"), dict):
        return review
    scores = {key: _score(raw["scores"].get(key)) for key in SCORE_KEYS}
    if any(value is None for value in scores.values()):
        return review
    review.scores = {key: float(value) for key, value in scores.items() if value is not None}
    unsafe = _texts(raw.get("safety_issues"))
    review.safety_issues = unsafe or []
    review.issues = [*review.safety_issues, *(_texts(raw.get("issues")) or [])][:10]
    review.fix = str(raw.get("fix") or "").strip()[:MAX_FIX_CHARS]
    review.why = " ".join(str(raw.get("why") or "").split())[:400]
    review.motion = " ".join(str(raw.get("motion") or "").split())[:400]
    review.keep = " ".join(str(raw.get("keep") or "").split())[:300]
    method = str(raw.get("method") or "").strip().lower()
    review.method = method if method in retakes.METHODS else ""
    review.leave_out = _texts(raw.get("leave_out")) or []
    minor = _texts(raw.get("minor"))
    review.minor = minor or []
    asked = str(raw.get("verdict") or "")
    if minor is not None and not review.issues:
        asked = PASS  # only small faults, so the scores decide
    review.verdict = decide(review.scores, asked, unsafe)
    return review


def decide(
    scores: dict[str, float], model_verdict: str = "", safety_issues: list[str] | None = None
) -> str:
    """pass, redo, or escalate (a safety problem goes to a person, never redone blind).

    ``safety_issues`` is None when the reviewer did not say whether there are any; then the
    score alone decides.
    """
    if not scores:
        return UNREVIEWED
    safety = scores.get("safety", 0)
    if safety_issues or safety < PASS_MIN or (safety < SAFETY_MIN and safety_issues is None):
        return ESCALATE
    if min(scores.values()) < PASS_MIN or model_verdict.strip().lower() == REDO:
        return REDO
    return PASS


def redo_feedback(review: ShotReview) -> str:
    """The note appended to the shot's prompt when it is regenerated."""
    parts = [review.fix] if review.fix else []
    if review.issues:
        parts.append("Avoid: " + "; ".join(review.issues[:4]))
    return " ".join(parts)[:MAX_FIX_CHARS]


def fix_of(review: ShotReview) -> retakes.Fix:
    return retakes.Fix(
        fix=review.fix,
        why=review.why,
        keep=review.keep,
        method=review.method,
        wrong=review.issues,
        leave_out=review.leave_out,
    )


def agree(review: ShotReview, fix: retakes.Fix) -> None:
    """Take over the agreed fix. What was seen in the clip stays as its own reviewer wrote it:
    they had more of its pictures than those who watched the whole draft."""
    review.fix = fix.fix or review.fix
    review.keep = fix.keep or review.keep
    review.why = review.why or fix.why
    review.issues = review.issues or fix.wrong
    if not review.method and fix.method in retakes.METHODS:
        review.method = fix.method
    if fix.movement:  # only those who saw the shots in a row can see this
        review.issues = [*review.issues, fix.movement][-10:]
        review.method = retakes.REFILM


def breaks_the_cut(review: ShotReview, fix: retakes.Fix) -> None:
    """The clip passed by itself, but moves wrongly next to the others. A person decides."""
    review.verdict, review.issues = ESCALATE, []
    review.why, review.method = fix.why or fix.movement, retakes.REFILM
    agree(review, fix)


def passed_review(shot: Mapping[str, Any], asset_id: str) -> ShotReview | None:
    """The stored review of this exact clip, when it passed."""
    stored = (shot.get("metadata") or {}).get("qc") or {}
    if stored.get("verdict") != PASS or stored.get("asset_id") != asset_id:
        return None
    return ShotReview(
        shot_id=str(shot["id"]),
        scores=dict(stored.get("scores") or {}),
        issues=list(stored.get("issues") or []),
        fix=str(stored.get("fix") or ""),
        verdict=PASS,
        model=str(stored.get("model") or ""),
    )


def summarize(reviews: list[ShotReview]) -> dict[str, Any]:
    """Counts and average scores for a QC pass."""
    scored = [r for r in reviews if r.scores]
    averages = (
        {key: round(sum(r.scores[key] for r in scored) / len(scored), 2) for key in SCORE_KEYS}
        if scored
        else {}
    )
    counts: dict[str, int] = {PASS: 0, REDO: 0, ESCALATE: 0, UNREVIEWED: 0}
    for review in reviews:
        counts[review.verdict] = counts.get(review.verdict, 0) + 1
    return {"shots": len(reviews), "counts": counts, "averages": averages}
