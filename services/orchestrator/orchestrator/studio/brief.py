"""The Producer's production brief: the studio's statement of work.

A person brings an idea to the Producer. The Producer asks clarifying
questions, fills in a ``ProductionBrief``, and the person locks it together
with its cost estimate. Nothing is generated before the brief is locked,
the same way theFactory never builds before the SOW is approved.

``brief_to_sow`` maps a brief onto the SOW fields theFactory's pipeline
already consumes, so the existing phases can run while they are migrated.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Final

from .platform_specs import PLATFORM_SPECS, aspect_ratios_for, get_platform_spec
from .production_tiers import PRODUCTION_TIERS, resolve_tier

CONTENT_TYPES: Final[tuple[str, ...]] = (
    "narrative",
    "explainer",
    "faceless_channel",
    "ad",
    "music_video",
    "other",
)

VISUAL_STYLES: Final[tuple[str, ...]] = ("photoreal", "stylized", "animation")

# Standing content rules for every production (decided 2026-12-20): everything
# is generated, no real footage or real people, no copyrighted material.
DEFAULT_CONTENT_RULES: Final[tuple[str, ...]] = (
    "All footage, characters, voices and music are generated; no real footage.",
    "Do not depict or imitate identifiable real people.",
    "Do not use copyrighted characters, music, logos or other protected material.",
)

DEFAULT_PLATFORMS: Final[tuple[str, ...]] = ("tiktok", "youtube_shorts", "youtube")


@dataclass(slots=True)
class Character:
    name: str
    description: str = ""
    voice: str = ""


@dataclass(slots=True)
class ProductionBrief:
    title: str
    logline: str
    content_type: str = "narrative"
    visual_style: str = "stylized"
    target_runtime_s: int = 90
    tier: str = "short"
    platforms: list[str] = field(default_factory=lambda: list(DEFAULT_PLATFORMS))
    aspect_ratios: list[str] = field(default_factory=list)
    synopsis: str = ""
    tone: str = ""
    audience: str = ""
    characters: list[Character] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)
    deliverables: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)
    content_rules: list[str] = field(default_factory=lambda: list(DEFAULT_CONTENT_RULES))
    budget_cap_usd: float | None = None
    locked: bool = False
    # Episodes of one series share their story and style bible and reuse each
    # other's character and location references (build-out PR 12b).
    series: str = ""
    # Set only on the derived copy ``direction.directed_brief`` makes from the Production
    # Designer's style guide; never part of the brief the user locks.
    look: str = ""
    location_looks: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        del data["look"], data["location_looks"]
        return data


def _str_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if str(v or "").strip()]


def _choice(value: Any, allowed: tuple[str, ...], default: str) -> str:
    raw = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    return raw if raw in allowed else default


def normalize_brief(raw: dict[str, Any]) -> tuple[ProductionBrief, list[str]]:
    """Build a brief from loose input. Returns the brief and the problems found.

    Problems are reasons the brief cannot be locked yet; the Producer turns them
    into clarifying questions.
    """
    issues: list[str] = []
    title = str(raw.get("title") or "").strip()
    logline = str(raw.get("logline") or raw.get("idea") or "").strip()
    if not title:
        issues.append("A working title is needed.")
    if not logline:
        issues.append("A one-sentence logline or idea is needed.")

    try:
        runtime = int(float(raw.get("target_runtime_s") or 0))
    except TypeError, ValueError, OverflowError:
        runtime = 0
    if runtime <= 0:
        issues.append("A target runtime in seconds is needed.")
        runtime = 90

    tier = resolve_tier(
        explicit=raw.get("tier"),
        runtime_s=runtime,
        text=" ".join([title, logline, str(raw.get("synopsis") or "")]),
    )
    tier_spec = PRODUCTION_TIERS[tier]
    if runtime < tier_spec.min_runtime_s or (
        tier_spec.max_runtime_s is not None and runtime >= tier_spec.max_runtime_s
    ):
        issues.append(f"A {runtime}s runtime does not fit the {tier_spec.label} tier.")

    platforms = []
    for key in _str_list(raw.get("platforms")) or list(DEFAULT_PLATFORMS):
        try:
            platforms.append(get_platform_spec(key).key)
        except KeyError:
            issues.append(f"Unknown platform: {key}.")
    if not platforms:
        platforms = list(DEFAULT_PLATFORMS)

    characters = []
    for item in raw.get("characters") or []:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            characters.append(
                Character(
                    name=str(item["name"]).strip(),
                    description=str(item.get("description") or "").strip(),
                    voice=str(item.get("voice") or "").strip(),
                )
            )
        elif isinstance(item, str) and item.strip():
            characters.append(Character(name=item.strip()))

    budget = raw.get("budget_cap_usd")
    try:
        budget_cap = float(budget) if budget not in (None, "") else None
    except TypeError, ValueError:
        budget_cap = None
        issues.append("The budget cap must be a number.")

    rules = list(DEFAULT_CONTENT_RULES)
    for extra in _str_list(raw.get("content_rules")):
        if extra not in rules:
            rules.append(extra)

    brief = ProductionBrief(
        title=title,
        logline=logline,
        content_type=_choice(raw.get("content_type"), CONTENT_TYPES, "narrative"),
        visual_style=_choice(raw.get("visual_style"), VISUAL_STYLES, "stylized"),
        target_runtime_s=runtime,
        tier=tier,
        platforms=platforms,
        aspect_ratios=aspect_ratios_for(platforms),
        synopsis=str(raw.get("synopsis") or "").strip(),
        tone=str(raw.get("tone") or "").strip(),
        audience=str(raw.get("audience") or "").strip(),
        characters=characters,
        locations=_str_list(raw.get("locations")),
        deliverables=_str_list(raw.get("deliverables")),
        acceptance_criteria=_str_list(raw.get("acceptance_criteria")),
        out_of_scope=_str_list(raw.get("out_of_scope")),
        content_rules=rules,
        budget_cap_usd=budget_cap,
        locked=False,
        series=" ".join(str(raw.get("series") or "").split())[:120],
    )
    if not brief.deliverables:
        brief.deliverables = default_deliverables(brief)
    issues.extend(screen_brief_for_rights(brief))
    return brief, issues


def default_deliverables(brief: ProductionBrief) -> list[str]:
    """One master per platform, plus captions and a thumbnail."""
    items = [
        f"{PLATFORM_SPECS[p].label} master ({PLATFORM_SPECS[p].aspect_ratio})"
        for p in brief.platforms
    ]
    items.append("Captions file (SRT)")
    items.append("Thumbnail")
    return items


_REAL_PERSON_RE = re.compile(
    r"\b(real\s+(?:person|people|footage)|celebrity|deep\s*fake|"
    r"(?:look|sound)s?\s+exactly\s+like|"
    r"stock\s+footage|archival\s+footage)\b",
    re.IGNORECASE,
)
_COPYRIGHT_RE = re.compile(
    r"(©|\(c\)|\btrademark(?:ed)?\b|\bcopyright(?:ed)?\b|\bofficial\s+(?:song|soundtrack)\b|"
    r"\bfan\s*(?:fic|film)\b|\bscene\s+from\b)",
    re.IGNORECASE,
)


def screen_brief_for_rights(brief: ProductionBrief) -> list[str]:
    """Flag text that asks for real people, real footage or protected material.

    A phrase screen, not legal clearance: it catches obvious requests so the
    Producer can ask about them, and Legal and Clearances reviews the rest.
    """
    text = " ".join(
        [brief.title, brief.logline, brief.synopsis, brief.tone]
        + [c.description + " " + c.voice for c in brief.characters]
    )
    return screen_text_for_rights(text, subject="brief")


def screen_text_for_rights(text: str, *, subject: str = "text") -> list[str]:
    """The phrase screen on any text: a brief, a script or a generation prompt."""
    flags: list[str] = []
    if _REAL_PERSON_RE.search(text):
        flags.append(
            f"The {subject} mentions real people or real footage; the studio only generates "
            "original characters and footage."
        )
    if _COPYRIGHT_RE.search(text):
        flags.append(
            f"The {subject} mentions copyrighted or trademarked material; the studio avoids it."
        )
    return flags


def lock_brief(
    brief: ProductionBrief, issues: list[str], *, cost_approved: bool
) -> ProductionBrief:
    """Lock the brief once nothing is open and the cost estimate is approved."""
    if issues:
        raise ValueError("Brief has open issues: " + "; ".join(issues))
    if not cost_approved:
        raise ValueError("The cost estimate must be approved before the brief is locked.")
    brief.locked = True
    return brief


def brief_to_sow(brief: ProductionBrief) -> dict[str, Any]:
    """Express a brief in the SOW fields the existing mission pipeline reads."""
    functional = [f"Tell this story: {brief.logline}"]
    if brief.synopsis:
        functional.append(f"Synopsis: {brief.synopsis}")
    functional.extend(
        f"Feature character {c.name}" + (f": {c.description}" if c.description else "")
        for c in brief.characters
    )
    functional.extend(f"Include location: {loc}" for loc in brief.locations)
    non_functional = [
        f"Runtime about {brief.target_runtime_s} seconds ({PRODUCTION_TIERS[brief.tier].label})",
        f"Visual style: {brief.visual_style}",
        f"Aspect ratios: {', '.join(brief.aspect_ratios)}",
    ]
    if brief.tone:
        non_functional.append(f"Tone: {brief.tone}")
    if brief.audience:
        non_functional.append(f"Audience: {brief.audience}")
    non_functional.extend(brief.content_rules)
    acceptance = list(brief.acceptance_criteria) or [
        f"Runtime within 10% of {brief.target_runtime_s} seconds",
        "Every platform master passes technical QC",
        "Characters stay consistent across shots",
    ]
    return {
        "title": brief.title,
        "summary": brief.logline,
        "functional_requirements": functional,
        "non_functional_requirements": non_functional,
        "deliverables": list(brief.deliverables),
        "acceptance_criteria": acceptance,
        "out_of_scope": list(brief.out_of_scope),
        "build_tier": brief.tier,
        "depth_mode": PRODUCTION_TIERS[brief.tier].depth_mode,
        "production_brief": brief.to_dict(),
    }
