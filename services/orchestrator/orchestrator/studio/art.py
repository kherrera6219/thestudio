"""The Art Reviewer: check reference images before any video is paid for. Pure.

Every shot is generated against the character and location references, so one bad
reference spoils many clips. The Art Reviewer looks at each new reference next to its
description and the style guide. A rejected one is made again once with the reviewer's
fix; if the second is rejected too, the shoot stops for a person before the first video.
Model calls live in ``studio_art.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from .brief import ProductionBrief
from .project_guidance import guidance
from .qc import image_block
from .script import style_bible
from .shoot import ReferenceJob

SCORE_KEYS: Final[tuple[str, ...]] = ("matches_description", "matches_style", "image_quality")
PASS_MIN: Final[float] = 6.0
PASS, REJECT, UNREVIEWED = "pass", "reject", "unreviewed"
# A reference with this verdict was replaced and is never used again.
REPLACED = "replaced"
# Made, and the run was stopped before anybody looked at it.
PENDING = "pending"
# Set on a rejected reference whose redo was stopped before it was made.
REDO = "redo"


def build_review_prompt(job: ReferenceJob, brief: ProductionBrief, *, mime: str, b64: str) -> str:
    usage = (
        "It must show one character with a clear, repeatable face and costume."
        if job.subject_kind == "character"
        else "It must show the place clearly, with no people in it. Small lettering that belongs "
        "to the place, such as numbers on a sports field or far signs, never comes out right: "
        "list it as an issue, but do not reject the picture for it alone."
    )
    return "\n".join(
        [
            f"You are the Art Reviewer. This image is the {job.subject_kind} reference for "
            f'"{job.name}". Every shot will be generated to match it, so be strict. {usage}',
            f"It was asked for as: {job.prompt}",
            f"Production look: {style_bible(brief)}",
            "Score each item from 0 to 10. Reject warped anatomy, garbled text, logos and "
            "anything that looks like a real person or an existing character.",
            *guidance("ART_REVIEWER", brief.content_type, brief.visual_style),
            "",
            image_block("Reference", mime, b64),
            "",
            'Return only JSON: {"scores": {"matches_description", "matches_style", '
            '"image_quality"}, "issues": [short strings], "fix": "what a new version must '
            'change, covering every issue", "verdict": "pass" or "reject"}. No markdown.',
        ]
    )


def parse_review(raw: Any, *, model: str = "") -> dict[str, Any]:
    """The verdict on one reference. An unusable answer leaves it unreviewed."""
    review: dict[str, Any] = {
        "verdict": UNREVIEWED,
        "scores": {},
        "issues": [],
        "fix": "",
        "model": model,
    }
    if not isinstance(raw, dict) or not isinstance(raw.get("scores"), dict):
        return review
    scores: dict[str, float] = {}
    for key in SCORE_KEYS:
        try:
            scores[key] = max(0.0, min(10.0, float(raw["scores"][key])))
        except KeyError, TypeError, ValueError:
            return review
    issues = raw.get("issues")
    review["scores"] = scores
    review["issues"] = (
        [str(i)[:300] for i in issues if str(i).strip()][:6] if isinstance(issues, list) else []
    )
    review["fix"] = str(raw.get("fix") or "").strip()[:400]
    said_no = str(raw.get("verdict") or "").strip().lower() == REJECT
    review["verdict"] = REJECT if said_no or min(scores.values()) < PASS_MIN else PASS
    return review


def redo_prompt(job: ReferenceJob, review: Mapping[str, Any]) -> str:
    """The reference prompt with the reviewer's fix and everything found wrong.

    The fix is one instruction and can leave a fault out, which the new picture then repeats.
    """
    fix = str(review.get("fix") or "").strip().rstrip(".")
    wrong = "; ".join(str(issue).strip().rstrip(".") for issue in review.get("issues") or [])
    orders = [f"Fix from review: {fix or wrong}."] if fix or wrong else []
    if fix and wrong:
        orders.append(f"None of these faults may come back: {wrong}.")
    return " ".join([job.prompt, *orders])[:4000]


def unfinished(asset: Mapping[str, Any]) -> bool:
    """A stop came before its review or its redo, so the next run goes on there."""
    review = (asset.get("metadata") or {}).get("art_review") or {}
    return review.get("verdict") == PENDING or bool(review.get(REDO))


def unseen(asset: Mapping[str, Any]) -> bool:
    """No model could look at it when it was made. Every shot copies it, so it gets another
    look before more shots do."""
    review = (asset.get("metadata") or {}).get("art_review") or {}
    return review.get("verdict") == UNREVIEWED and str(asset.get("uri")).startswith("s3://")


def is_replaced(asset: Mapping[str, Any]) -> bool:
    review = (asset.get("metadata") or {}).get("art_review") or {}
    return review.get("verdict") == REPLACED
