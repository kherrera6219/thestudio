"""Shot routing across video models (build-out PR 11).

The Director of Photography sends each shot to the video model that suits it
and to the specialist who owns it. Routing is by shot type: dialogue shots go to
the model that generates lip-synced speech, visual-effects shots to the VFX
Specialist, and the rest by visual style. Operators override the table with
``STUDIO_VIDEO_ROUTES`` (``"photoreal=gemini,animation=xai"``).

When comparison is on, a shot also gets an alternate take from a second model,
Creative QC scores both, and the better take wins; the winner is recorded per
shot so the studio learns which model suits which shot type. Pure: the engine
that runs the takes is ``studio_shoot.py``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from .cost import SHOT_SECONDS
from .roster import STUDIO_ROSTER_BY_ID, shot_specialist_for_style

VFX_AGENT_ID: Final[str] = "STUDIO-20-VFX"
DIALOGUE_KEY: Final[str] = "dialogue"
VFX_KEY: Final[str] = "vfx"
LONG_KEY: Final[str] = "long"
# Clips longer than this route as long shots. Ten seconds is the usual length, so those go by
# their look.
LONG_SHOT_S: Final[float] = SHOT_SECONDS

# Gemini Omni generates speech with the picture, so dialogue stays on Gemini (lip sync
# relies on it). Both models run to 15 s per clip; long shots go to Grok Imagine, whose
# 1080p is native.
DEFAULT_ROUTES: Final[dict[str, str]] = {
    DIALOGUE_KEY: "gemini",
    LONG_KEY: "xai",
    VFX_KEY: "xai",
    "photoreal": "gemini",
    "stylized": "gemini",
    "animation": "xai",
}
# Who films the shots of a model that has no key. Otherwise the default model does.
STAND_INS: Final[dict[str, str]] = {"xai": "seedance"}
ROUTE_KEYS: Final[frozenset[str]] = frozenset(DEFAULT_ROUTES)

COMPARE_OFF: Final[str] = "off"
COMPARE_SAMPLE: Final[str] = "sample"  # the first shot of each scene
COMPARE_ALL: Final[str] = "all"
COMPARE_MODES: Final[frozenset[str]] = frozenset({COMPARE_OFF, COMPARE_SAMPLE, COMPARE_ALL})


@dataclass(frozen=True, slots=True)
class ShotRoute:
    """Where one shot goes: its specialist, its model and, when comparing, a second model."""

    shot_id: str
    specialist_id: str
    provider: str
    alternate: str
    shot_type: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "shot_id": self.shot_id,
            "specialist_id": self.specialist_id,
            "provider": self.provider,
            "alternate": self.alternate,
            "shot_type": self.shot_type,
            "reason": self.reason,
        }


def parse_routes(raw: str | None) -> dict[str, str]:
    """The routing table: defaults overlaid with ``key=provider`` pairs. Bad pairs are ignored."""
    routes = dict(DEFAULT_ROUTES)
    for part in str(raw or "").split(","):
        key, sep, provider = part.partition("=")
        key, provider = key.strip().lower(), provider.strip().lower()
        if sep and key in ROUTE_KEYS and provider:
            routes[key] = provider
    return routes


def compare_mode(value: Any) -> str:
    """``off``, ``sample`` or ``all``; anything else is off."""
    text = str(value or "").strip().lower()
    return text if text in COMPARE_MODES else COMPARE_OFF


def is_vfx(shot: Mapping[str, Any]) -> bool:
    if shot.get("vfx") is True or (shot.get("metadata") or {}).get("vfx") is True:
        return True
    return str(shot.get("style") or "").strip().lower() == VFX_KEY


def shot_type(shot: Mapping[str, Any]) -> str:
    """The routing key for a shot: vfx, dialogue, long, or its visual style."""
    if is_vfx(shot):
        return VFX_KEY
    if str(shot.get("dialogue") or "").strip():
        return DIALOGUE_KEY
    if float(shot.get("duration_s") or 0) > LONG_SHOT_S:
        return LONG_KEY
    style = str(shot.get("style") or "").strip().lower()
    return style if style in ROUTE_KEYS else "stylized"


def specialist_for(shot: Mapping[str, Any]) -> str:
    """The role that owns the shot: the VFX Specialist or the style's Shot Specialist."""
    if is_vfx(shot):
        return VFX_AGENT_ID
    return shot_specialist_for_style(str(shot.get("style") or "")).agent_id


def wants_comparison(mode: str, *, first_in_scene: bool) -> bool:
    if mode == COMPARE_ALL:
        return True
    return mode == COMPARE_SAMPLE and first_in_scene


def route_shot(
    shot: Mapping[str, Any],
    available: Sequence[str],
    *,
    routes: Mapping[str, str] | None = None,
    compare: bool = False,
) -> ShotRoute:
    """Route one shot among the configured video providers (default first)."""
    if not available:
        raise LookupError("No video provider is configured; set one in Settings.")
    table = dict(routes or DEFAULT_ROUTES)
    kind = shot_type(shot)
    wanted = table.get(kind, "")
    if wanted in available:
        provider, reason = wanted, f"{kind} shots go to {wanted}"
    else:
        stand_in = STAND_INS.get(wanted, "")
        provider = stand_in if stand_in in available else available[0]
        reason = (
            f"{kind} shots prefer {wanted}, which is not configured; using {provider}"
            if wanted
            else f"no route for {kind}; using {provider}"
        )
    alternate = ""
    if compare:
        alternate = next((name for name in available if name != provider), "")
    return ShotRoute(
        shot_id=str(shot.get("id") or ""),
        specialist_id=specialist_for(shot),
        provider=provider,
        alternate=alternate,
        shot_type=kind,
        reason=reason,
    )


def plan_routes(
    plan: Sequence[Mapping[str, Any]],
    available: Sequence[str],
    *,
    routes: Mapping[str, str] | None = None,
    mode: str = COMPARE_OFF,
) -> dict[str, ShotRoute]:
    """Route every shot in a shot plan, keyed by shot id."""
    routed: dict[str, ShotRoute] = {}
    for scene in plan:
        for index, shot in enumerate(scene.get("shots") or []):
            route = route_shot(
                shot,
                available,
                routes=routes,
                compare=wants_comparison(mode, first_in_scene=index == 0),
            )
            routed[route.shot_id] = route
    return routed


def pick_winner(takes: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The best-scored succeeded take; ties go to the earlier take. None without scores."""
    scored = [
        t
        for t in takes
        if t.get("status") in {"succeeded", "selected"} and isinstance(t.get("score"), int | float)
    ]
    if not scored:
        return None
    return max(scored, key=lambda t: (float(t["score"]), -int(t.get("take_number") or 0)))


def comparison_record(
    takes: Sequence[Mapping[str, Any]], winner: Mapping[str, Any], *, shot_type: str = ""
) -> dict[str, Any]:
    """What a shot keeps about a model comparison: each model's score and the winner."""
    return {
        "shot_type": shot_type,
        "winner_take_id": winner.get("take_id"),
        "winner_asset_id": winner.get("asset_id"),
        "winner_provider": winner.get("provider"),
        "winner_model": winner.get("model"),
        "entries": [
            {
                "take_id": t.get("take_id"),
                "provider": t.get("provider"),
                "model": t.get("model"),
                "score": t.get("score"),
            }
            for t in takes
            if isinstance(t.get("score"), int | float)
        ],
    }


def comparison_winners(plan: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Shot id to the asset that won its model comparison, for shots that have one."""
    winners: dict[str, str] = {}
    for scene in plan:
        for shot in scene.get("shots") or []:
            record = (shot.get("metadata") or {}).get("model_comparison") or {}
            asset_id = record.get("winner_asset_id")
            if asset_id:
                winners[str(shot.get("id"))] = str(asset_id)
    return winners


def shot_comparisons(plan: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every shot's comparison record, with its shot id."""
    found: list[dict[str, Any]] = []
    for scene in plan:
        for shot in scene.get("shots") or []:
            record = (shot.get("metadata") or {}).get("model_comparison")
            if isinstance(record, dict) and record.get("winner_provider"):
                found.append({"shot_id": str(shot.get("id")), **record})
    return found


def tally_wins(comparisons: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Wins per model, split by shot type: ``{"gemini/omni": {"dialogue": 2}}``."""
    wins: dict[str, dict[str, int]] = {}
    for record in comparisons:
        label = f"{record.get('winner_provider')}/{record.get('winner_model')}"
        kind = str(record.get("shot_type") or "unknown")
        wins.setdefault(label, {}).setdefault(kind, 0)
        wins[label][kind] += 1
    return wins


def specialist_name(agent_id: str) -> str:
    agent = STUDIO_ROSTER_BY_ID.get(agent_id)
    return agent.name if agent else agent_id
