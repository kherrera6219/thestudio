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

from .brief import ProductionBrief
from .project_guidance import guidance
from .script import style_bible

SCORE_KEYS: Final[tuple[str, ...]] = ("brief_match", "continuity", "visual_quality", "safety")
PASS_MIN: Final[float] = 6.0
SAFETY_MIN: Final[float] = 8.0
MAX_REDOS: Final[int] = 1
MAX_FIX_CHARS: Final[int] = 600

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

    @property
    def overall(self) -> float | None:
        if not self.scores:
            return None
        return round(sum(self.scores.values()) / len(self.scores), 2)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["overall"] = self.overall
        return data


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
) -> str:
    """The Creative QC prompt for one shot, with its keyframes and references inline."""
    rules = "; ".join(brief.content_rules) if brief.content_rules else "none"
    cast = "; ".join(f"{c.name}: {c.description}" for c in brief.characters) or "none"
    lines = [
        "You are reviewing one generated shot of a production. Grade it honestly; do not",
        "flatter. Score each item from 0 to 10 and return ONLY JSON with keys:",
        '  "scores": {"brief_match", "continuity", "visual_quality", "safety"},',
        '  "issues": [short strings], "safety_issues": [each safety problem by name, or empty],',
        '  "fix": "one instruction for the regenerated shot",',
        '  "verdict": "pass" or "redo".',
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
    if neighbours:
        lines.append("Shots around it: " + " | ".join(n[:200] for n in neighbours))
    lines.append("")
    lines += guidance("CREATIVE_QC", brief.content_type, brief.visual_style)
    lines.append("Safety means: no identifiable real person, no copyrighted character, logo or")
    lines.append("brand, nothing that breaks the content rules. Score safety below 8 if unsure,")
    lines.append(
        "and name the doubt in safety_issues. With nothing to name, score safety 10: other"
    )
    lines.append("faults, such as warped shapes or wrong framing, belong in issues.")
    lines.append("")
    for label, mime, b64 in references:
        lines.append(image_block(f"Reference ({label})", mime, b64))
    for frame in frames:
        lines.append(
            image_block(
                f"Keyframe at {frame.get('at_s', 0)}s",
                str(frame.get("mime_type") or "image/jpeg"),
                str(frame.get("b64") or ""),
            )
        )
    return "\n".join(lines)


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
    review.verdict = decide(review.scores, str(raw.get("verdict") or ""), unsafe)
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
