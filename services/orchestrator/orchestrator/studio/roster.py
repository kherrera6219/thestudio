"""Studio agent roster.

The roster reuses theFactory's ``AgentDefinition`` record and its category
vocabulary so the existing registry, heartbeat and routing code can load it:

- ``interface`` / ``executive`` — Producer and Director.
- ``pod_manager``  — a department head (a "pod" is now a department).
- ``pod_audit``    — a department reviewer.
- ``specialist``   — a craft specialist. Shot specialists are one per video
  model, the way theFactory had one specialist per programming language.
- ``support``      — cross-cutting roles (cost, legal, QC, packaging).
"""

from __future__ import annotations

from typing import Final

from ..agent_registry import AgentDefinition

DEPARTMENTS: Final[tuple[str, ...]] = (
    "Story",
    "Art and Look",
    "Camera and Shots",
    "Sound and Post",
)


def _agent(
    index: int,
    agent_id: str,
    short_code: str,
    name: str,
    tier: str,
    pod: str,
    role: str,
    category: str,
    specialties: tuple[str, ...] = (),
) -> AgentDefinition:
    return AgentDefinition(
        index=index,
        agent_id=agent_id,
        short_code=short_code,
        name=name,
        tier=tier,
        pod=pod,
        role=role,
        category=category,
        specialties=specialties,
        # Studio roles run as in-process model calls made by the orchestrator,
        # so their heartbeats are synthesized rather than probed in a worker.
        runtime_class="synthesized_heartbeat",
    )


STUDIO_ROSTER: Final[tuple[AgentDefinition, ...]] = (
    # Executive & interface
    _agent(
        1,
        "STUDIO-01-PRODUCER",
        "PRODUCER",
        "Producer",
        "User Interface",
        "User Interface",
        "Turns an idea into a locked production brief, tier and cost estimate",
        "interface",
    ),
    _agent(
        2,
        "STUDIO-02-DIRECTOR",
        "DIRECTOR",
        "Director",
        "Executive",
        "Executive",
        "Creative vision, sequence breakdown, department routing and cut approval",
        "executive",
    ),
    # Story department
    _agent(
        3,
        "STUDIO-03-HEAD-WRITER",
        "HEAD_WRITER",
        "Head Writer",
        "Department",
        "Story",
        "Runs the story department and owns the script",
        "pod_manager",
    ),
    _agent(
        4,
        "STUDIO-04-SCRIPT-EDITOR",
        "SCRIPT_EDITOR",
        "Script Editor",
        "Department",
        "Story",
        "Reviews scripts for structure, pacing and the brief",
        "pod_audit",
    ),
    _agent(
        5,
        "STUDIO-05-SCREENWRITER",
        "SCREENWRITER",
        "Screenwriter",
        "Specialist",
        "Story",
        "Writes scenes, action and structure",
        "specialist",
        ("script", "treatment"),
    ),
    _agent(
        6,
        "STUDIO-06-DIALOGUE",
        "DIALOGUE",
        "Dialogue Writer",
        "Specialist",
        "Story",
        "Writes dialogue and narration",
        "specialist",
        ("dialogue", "narration"),
    ),
    _agent(
        7,
        "STUDIO-07-HOOK-WRITER",
        "HOOK_WRITER",
        "Hook Writer",
        "Specialist",
        "Story",
        "Writes the opening seconds and retention beats for short-form",
        "specialist",
        ("hook", "short_form"),
    ),
    _agent(
        8,
        "STUDIO-08-RESEARCHER",
        "RESEARCHER",
        "Researcher",
        "Specialist",
        "Story",
        "Fact-checks explainers and gathers reference material",
        "specialist",
        ("research", "fact_check"),
    ),
    # Art and look department
    _agent(
        9,
        "STUDIO-09-PRODUCTION-DESIGNER",
        "PRODUCTION_DESIGNER",
        "Production Designer",
        "Department",
        "Art and Look",
        "Owns the visual style bible",
        "pod_manager",
    ),
    _agent(
        10,
        "STUDIO-10-ART-REVIEWER",
        "ART_REVIEWER",
        "Art Reviewer",
        "Department",
        "Art and Look",
        "Reviews look development against the style bible",
        "pod_audit",
    ),
    _agent(
        11,
        "STUDIO-11-CHARACTER-DESIGNER",
        "CHARACTER_DESIGNER",
        "Character Designer",
        "Specialist",
        "Art and Look",
        "Creates character reference sheets that keep faces and costumes consistent",
        "specialist",
        ("character_sheet",),
    ),
    _agent(
        12,
        "STUDIO-12-ENVIRONMENT-DESIGNER",
        "ENVIRONMENT_DESIGNER",
        "Environment Designer",
        "Specialist",
        "Art and Look",
        "Designs locations and sets",
        "specialist",
        ("environment",),
    ),
    _agent(
        13,
        "STUDIO-13-STORYBOARD",
        "STORYBOARD",
        "Storyboard Artist",
        "Specialist",
        "Art and Look",
        "Draws storyboards and shot frames",
        "specialist",
        ("storyboard", "keyframe"),
    ),
    # Camera and shots department
    _agent(
        14,
        "STUDIO-14-DP",
        "DP",
        "Director of Photography",
        "Department",
        "Camera and Shots",
        "Plans shots, camera and lighting; routes shots to models",
        "pod_manager",
    ),
    _agent(
        15,
        "STUDIO-15-CONTINUITY",
        "CONTINUITY",
        "Continuity Reviewer",
        "Department",
        "Camera and Shots",
        "Checks faces, costumes, props and sets across shots",
        "pod_audit",
    ),
    _agent(
        16,
        "STUDIO-16-SHOT-PHOTOREAL",
        "SHOT_PHOTOREAL",
        "Shot Specialist: Photoreal",
        "Specialist",
        "Camera and Shots",
        "Generates lifelike shots",
        "specialist",
        ("video", "photoreal"),
    ),
    _agent(
        17,
        "STUDIO-17-SHOT-STYLIZED",
        "SHOT_STYLIZED",
        "Shot Specialist: Stylized",
        "Specialist",
        "Camera and Shots",
        "Generates stylized and cinematic shots",
        "specialist",
        ("video", "stylized"),
    ),
    _agent(
        18,
        "STUDIO-18-SHOT-ANIMATION",
        "SHOT_ANIMATION",
        "Shot Specialist: Animation",
        "Specialist",
        "Camera and Shots",
        "Generates 2D and 3D animated shots",
        "specialist",
        ("video", "animation"),
    ),
    _agent(
        19,
        "STUDIO-19-PERFORMANCE",
        "PERFORMANCE",
        "Performance and Lip Sync",
        "Specialist",
        "Camera and Shots",
        "Generates talking characters and syncs lips to dialogue",
        "specialist",
        ("lip_sync", "performance"),
    ),
    _agent(
        20,
        "STUDIO-20-VFX",
        "VFX",
        "VFX Specialist",
        "Specialist",
        "Camera and Shots",
        "Effects, compositing and shot fixes",
        "specialist",
        ("vfx", "composite"),
    ),
    # Sound and post department
    _agent(
        21,
        "STUDIO-21-POST-SUPERVISOR",
        "POST_SUPERVISOR",
        "Post Supervisor",
        "Department",
        "Sound and Post",
        "Runs edit, sound and finishing",
        "pod_manager",
    ),
    _agent(
        22,
        "STUDIO-22-MIX-REVIEWER",
        "MIX_REVIEWER",
        "Mix Reviewer",
        "Department",
        "Sound and Post",
        "Reviews the edit, mix, loudness and captions",
        "pod_audit",
    ),
    _agent(
        23,
        "STUDIO-23-VOICE",
        "VOICE",
        "Voice Casting",
        "Specialist",
        "Sound and Post",
        "Casts and generates character voices and narration",
        "specialist",
        ("voice", "narration"),
    ),
    _agent(
        24,
        "STUDIO-24-COMPOSER",
        "COMPOSER",
        "Composer",
        "Specialist",
        "Sound and Post",
        "Generates original score",
        "specialist",
        ("music",),
    ),
    _agent(
        25,
        "STUDIO-25-SOUND-EFFECTS",
        "SOUND_EFFECTS",
        "Sound Effects",
        "Specialist",
        "Sound and Post",
        "Generates sound effects and ambience",
        "specialist",
        ("sfx",),
    ),
    _agent(
        26,
        "STUDIO-26-EDITOR",
        "EDITOR",
        "Editor",
        "Specialist",
        "Sound and Post",
        "Assembles shots into the cut",
        "specialist",
        ("edit", "timeline"),
    ),
    _agent(
        27,
        "STUDIO-27-COLORIST",
        "COLORIST",
        "Colorist",
        "Specialist",
        "Sound and Post",
        "Color grades the cut",
        "specialist",
        ("color",),
    ),
    _agent(
        28,
        "STUDIO-28-TITLES",
        "TITLES",
        "Titles and Captions",
        "Specialist",
        "Sound and Post",
        "Titles, lower thirds and captions",
        "specialist",
        ("titles", "captions"),
    ),
    # Support ring
    _agent(
        29,
        "STUDIO-29-LINE-PRODUCER",
        "LINE_PRODUCER",
        "Line Producer",
        "Support Ring",
        "Support Ring",
        "Estimates and tracks production cost against the approved cap",
        "support",
    ),
    _agent(
        30,
        "STUDIO-30-LEGAL",
        "LEGAL",
        "Legal and Clearances",
        "Support Ring",
        "Support Ring",
        "Screens for real-person likeness and copyrighted material",
        "support",
    ),
    _agent(
        31,
        "STUDIO-31-SAFETY",
        "SAFETY",
        "Safety",
        "Support Ring",
        "Support Ring",
        "Content safety and platform policy checks",
        "support",
    ),
    _agent(
        32,
        "STUDIO-32-ARCHIVIST",
        "ARCHIVIST",
        "Archivist",
        "Support Ring",
        "Support Ring",
        "Keeps the story and style bible in the knowledge store",
        "support",
    ),
    _agent(
        33,
        "STUDIO-33-VERSION-KEEPER",
        "VERSION_KEEPER",
        "Version Keeper",
        "Support Ring",
        "Support Ring",
        "Tracks cuts, takes and accepted versions",
        "support",
    ),
    _agent(
        34,
        "STUDIO-34-RENDER-WRANGLER",
        "RENDER_WRANGLER",
        "Render Wrangler",
        "Support Ring",
        "Support Ring",
        "Runs render and assembly jobs",
        "support",
    ),
    _agent(
        35,
        "STUDIO-35-TECHNICAL-QC",
        "TECHNICAL_QC",
        "Technical QC",
        "Support Ring",
        "Support Ring",
        "Checks resolution, frame rate, duration, loudness and artifacts",
        "support",
    ),
    _agent(
        36,
        "STUDIO-36-CREATIVE-QC",
        "CREATIVE_QC",
        "Creative QC",
        "Support Ring",
        "Support Ring",
        "Watches the cut and scores it against the brief",
        "support",
    ),
    _agent(
        37,
        "STUDIO-37-PACKAGER",
        "PACKAGER",
        "Platform Packager",
        "Support Ring",
        "Support Ring",
        "Builds platform masters, thumbnails, titles and descriptions",
        "support",
    ),
    _agent(
        38,
        "STUDIO-38-AUDIENCE",
        "AUDIENCE",
        "Audience Analyst",
        "Support Ring",
        "Support Ring",
        "Advises on hooks, pacing and format per platform",
        "support",
    ),
)

STUDIO_ROSTER_BY_ID: Final[dict[str, AgentDefinition]] = {a.agent_id: a for a in STUDIO_ROSTER}

# Shot specialist per visual style. The Director of Photography routes each
# shot to one of these; each specialist is then bound to a video provider.
SHOT_SPECIALIST_BY_STYLE: Final[dict[str, str]] = {
    "photoreal": "STUDIO-16-SHOT-PHOTOREAL",
    "stylized": "STUDIO-17-SHOT-STYLIZED",
    "animation": "STUDIO-18-SHOT-ANIMATION",
}


# Model tier per role (build-out plan, "Roles that come online"). ``flagship``
# is the strongest and slowest model a provider offers, ``economy`` the cheapest.
_FLAGSHIP: Final[frozenset[str]] = frozenset(
    {
        "STUDIO-02-DIRECTOR",
        "STUDIO-04-SCRIPT-EDITOR",
        "STUDIO-10-ART-REVIEWER",
        "STUDIO-15-CONTINUITY",
        "STUDIO-22-MIX-REVIEWER",
        "STUDIO-30-LEGAL",
        "STUDIO-31-SAFETY",
        "STUDIO-36-CREATIVE-QC",
    }
)
_ECONOMY: Final[frozenset[str]] = frozenset(
    {
        "STUDIO-21-POST-SUPERVISOR",
        "STUDIO-23-VOICE",
        "STUDIO-24-COMPOSER",
        "STUDIO-25-SOUND-EFFECTS",
        "STUDIO-27-COLORIST",
        "STUDIO-28-TITLES",
        "STUDIO-29-LINE-PRODUCER",
        "STUDIO-32-ARCHIVIST",
        "STUDIO-33-VERSION-KEEPER",
        "STUDIO-34-RENDER-WRANGLER",
        "STUDIO-35-TECHNICAL-QC",
        "STUDIO-37-PACKAGER",
        "STUDIO-38-AUDIENCE",
    }
)

STUDIO_MODEL_TIER: Final[dict[str, str]] = {
    a.agent_id: (
        "flagship"
        if a.agent_id in _FLAGSHIP
        else "economy"
        if a.agent_id in _ECONOMY
        else "advanced"
    )
    for a in STUDIO_ROSTER
}

# The build-out PR in which each role starts doing real work. Roles whose PR has
# not landed are listed on the Agents page as planned, not as idle workers.
_ONLINE_GROUPS: Final[tuple[tuple[int, tuple[str, ...]], ...]] = (
    (2, ("PRODUCER", "LINE_PRODUCER", "LEGAL")),
    (3, ("DIRECTOR", "ARCHIVIST", "VERSION_KEEPER", "AUDIENCE")),
    (
        4,
        (
            "HEAD_WRITER",
            "SCRIPT_EDITOR",
            "SCREENWRITER",
            "DIALOGUE",
            "HOOK_WRITER",
            "RESEARCHER",
            "STORYBOARD",
        ),
    ),
    (
        6,
        (
            "PRODUCTION_DESIGNER",
            "ART_REVIEWER",
            "CHARACTER_DESIGNER",
            "ENVIRONMENT_DESIGNER",
            "DP",
            "SHOT_PHOTOREAL",
            "SHOT_STYLIZED",
            "SHOT_ANIMATION",
            "PERFORMANCE",
        ),
    ),
    (
        7,
        (
            "POST_SUPERVISOR",
            "EDITOR",
            "VOICE",
            "COMPOSER",
            "SOUND_EFFECTS",
            "COLORIST",
            "TITLES",
            "RENDER_WRANGLER",
            "TECHNICAL_QC",
            "PACKAGER",
        ),
    ),
    (8, ("CONTINUITY", "MIX_REVIEWER", "CREATIVE_QC", "SAFETY")),
    (11, ("VFX",)),
)

ONLINE_IN_BUILD_PR: Final[dict[str, int]] = {
    a.agent_id: pr for pr, codes in _ONLINE_GROUPS for a in STUDIO_ROSTER if a.short_code in codes
}

# Build-out PRs merged so far. Bump this as each PR lands.
BUILD_PROGRESS: Final[int] = 11


def model_tier(agent_id: str) -> str:
    """Return ``flagship``, ``advanced`` or ``economy`` for a studio role."""
    return STUDIO_MODEL_TIER[agent_id]


def is_online(agent_id: str, progress: int = BUILD_PROGRESS) -> bool:
    """Return True when the role's build-out PR has landed."""
    return ONLINE_IN_BUILD_PR[agent_id] <= progress


# How each role's job gets done today, shown on the Agents page:
# ``model``  — the role makes its own model calls, with its own instructions;
# ``shared`` — another role's call covers it (the value names that role);
# ``step``   — studio code or a media model does the work, with no language model call.
_MODEL_ROLES: Final[frozenset[str]] = frozenset(
    {
        "PRODUCER",
        "DIRECTOR",
        "HEAD_WRITER",
        "SCRIPT_EDITOR",
        "RESEARCHER",
        "PRODUCTION_DESIGNER",
        "ART_REVIEWER",
        "DP",
        "MIX_REVIEWER",
        "LEGAL",
        "CREATIVE_QC",
        "AUDIENCE",
    }
)
_SHARED_ROLES: Final[dict[str, str]] = {
    "SCREENWRITER": "HEAD_WRITER",
    "DIALOGUE": "HEAD_WRITER",
    "HOOK_WRITER": "HEAD_WRITER",
    "CONTINUITY": "CREATIVE_QC",
    "SAFETY": "CREATIVE_QC",
}


def runs_as(agent_id: str) -> str:
    """``model``, ``shared`` or ``step``: how the role's job gets done."""
    code = STUDIO_ROSTER_BY_ID[agent_id].short_code
    if code in _MODEL_ROLES:
        return "model"
    return "shared" if code in _SHARED_ROLES else "step"


def done_by(agent_id: str) -> str | None:
    """The name of the role that covers a ``shared`` role, else None."""
    host = _SHARED_ROLES.get(STUDIO_ROSTER_BY_ID[agent_id].short_code)
    return next((a.name for a in STUDIO_ROSTER if a.short_code == host), None)


def covered_by(short_code: str) -> tuple[str, ...]:
    """The short codes of the roles whose work this role's model calls also do."""
    return tuple(code for code, host in _SHARED_ROLES.items() if host == short_code)


def get_studio_agent(agent_id: str) -> AgentDefinition:
    """Return the roster entry for ``agent_id`` or raise ``KeyError``."""
    return STUDIO_ROSTER_BY_ID[agent_id]


def agents_in_department(department: str) -> tuple[AgentDefinition, ...]:
    """Return every agent whose pod is ``department``, in roster order."""
    return tuple(a for a in STUDIO_ROSTER if a.pod == department)


def department_head(department: str) -> AgentDefinition:
    """Return the department's head (its ``pod_manager``)."""
    for agent in agents_in_department(department):
        if agent.category == "pod_manager":
            return agent
    raise KeyError(department)


def department_reviewer(department: str) -> AgentDefinition:
    """Return the department's reviewer (its ``pod_audit``)."""
    for agent in agents_in_department(department):
        if agent.category == "pod_audit":
            return agent
    raise KeyError(department)


def shot_specialist_for_style(style: str) -> AgentDefinition:
    """Route a shot to its specialist by visual style; unknown styles go to stylized."""
    key = str(style or "").strip().lower()
    agent_id = SHOT_SPECIALIST_BY_STYLE.get(key, SHOT_SPECIALIST_BY_STYLE["stylized"])
    return STUDIO_ROSTER_BY_ID[agent_id]
