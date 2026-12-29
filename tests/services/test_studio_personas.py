"""Every studio role has its own full persona, and its model calls receive all of it."""

from __future__ import annotations

import importlib
import itertools
import re

import pytest

agent_personas = importlib.import_module("orchestrator.agent_personas")
flow = importlib.import_module("orchestrator.studio.flow")
llm_safety = importlib.import_module("orchestrator.llm_safety")
art = importlib.import_module("orchestrator.studio.art")
brief_rules = importlib.import_module("orchestrator.studio.brief")
comic = importlib.import_module("orchestrator.studio.comic")
direction = importlib.import_module("orchestrator.studio.direction")
episode = importlib.import_module("orchestrator.studio.episode")
feature = importlib.import_module("orchestrator.studio.feature")
final_review = importlib.import_module("orchestrator.studio.final_review")
personas = importlib.import_module("orchestrator.studio.personas")
producer = importlib.import_module("orchestrator.studio.producer")
project_guidance = importlib.import_module("orchestrator.studio.project_guidance")
qc = importlib.import_module("orchestrator.studio.qc")
spotting = importlib.import_module("orchestrator.studio.spotting")
roster = importlib.import_module("orchestrator.studio.roster")
script = importlib.import_module("orchestrator.studio.script")
shoot = importlib.import_module("orchestrator.studio.shoot")
studio_generation = importlib.import_module("orchestrator.studio_generation")
studio_intake = importlib.import_module("orchestrator.studio_intake")

ROLES = [a.short_code for a in roster.STUDIO_ROSTER]
LISTS = ("background", "traits", "methods", "standards", "avoid", "tools")
MINIMUM = {"background": 3, "traits": 3, "methods": 4, "standards": 2, "avoid": 2, "tools": 2}
# Enough room for a full persona, small enough to send with every reviewed shot.
MAX_PROMPT_CHARS = 6000


def _brief(content_type: str = "ad", visual_style: str = "animation"):
    brief, _issues = brief_rules.normalize_brief(
        {
            "title": "Lantern",
            "logline": "A lantern maker lights a dark street.",
            "content_type": content_type,
            "visual_style": visual_style,
            "target_runtime_s": 60,
            "characters": [{"name": "Mara", "description": "a lantern maker"}],
        }
    )
    return brief


def test_personas_and_guidance_cover_exactly_the_roster() -> None:
    assert set(personas.STUDIO_PERSONAS) == set(ROLES)
    assert set(project_guidance.TYPE_GUIDANCE) == set(ROLES)
    assert set(project_guidance.STYLE_GUIDANCE) <= set(ROLES)


@pytest.mark.parametrize("code", ROLES)
def test_every_persona_is_full(code: str) -> None:
    persona = personas.STUDIO_PERSONAS[code]
    assert persona.scope.endswith(".")
    for name in LISTS:
        items = getattr(persona, name)
        assert len(items) >= MINIMUM[name], f"{code}.{name} is thin"
        assert all(item.strip() == item and item for item in items)
    if roster.runs_as(next(a.agent_id for a in roster.STUDIO_ROSTER if a.short_code == code)) == (
        "model"
    ):
        assert len(persona.methods) >= 6, f"{code} makes AI decisions and needs more method"


def test_no_two_roles_share_a_trait_background_method_standard_or_mistake() -> None:
    seen: dict[str, str] = {}
    for code, persona in personas.STUDIO_PERSONAS.items():
        for item in itertools.chain(
            persona.background, persona.traits, persona.standards, persona.avoid
        ):
            assert item not in seen, f"{code} repeats {seen.get(item)}: {item}"
            seen[item] = code


def test_guidance_covers_every_project_type_and_look() -> None:
    for code in ROLES:
        assert set(project_guidance.TYPE_GUIDANCE[code]) == set(brief_rules.CONTENT_TYPES), code
    for code, styles in project_guidance.STYLE_GUIDANCE.items():
        assert set(styles) == set(brief_rules.VISUAL_STYLES), code
    assert set(project_guidance.TYPE_LABELS) == set(brief_rules.CONTENT_TYPES)
    assert set(project_guidance.STYLE_LABELS) == set(brief_rules.VISUAL_STYLES)


@pytest.mark.parametrize("agent", roster.STUDIO_ROSTER, ids=lambda a: a.short_code)
def test_the_system_prompt_carries_the_whole_persona(agent) -> None:
    prompt = agent_personas.build_agent_system_prompt(agent)
    persona = personas.STUDIO_PERSONAS[agent.short_code]
    for name in LISTS:
        for item in getattr(persona, name):
            assert item in prompt
    assert len(prompt) <= MAX_PROMPT_CHARS
    assert not llm_safety.check_outbound_prompt(prompt, "persona")


def test_a_lead_role_carries_the_craft_of_the_roles_it_covers() -> None:
    assert roster.covered_by("HEAD_WRITER") == ("SCREENWRITER", "DIALOGUE", "HOOK_WRITER")
    assert roster.covered_by("CREATIVE_QC") == ("SAFETY",)
    assert roster.covered_by("DIRECTOR") == ()
    for code, host in roster._SHARED_ROLES.items():
        lead = next(a for a in roster.STUDIO_ROSTER if a.short_code == host)
        prompt = agent_personas.build_agent_system_prompt(lead)
        persona = personas.STUDIO_PERSONAS[code]
        for item in (*persona.methods, *persona.standards, *persona.avoid):
            assert item in prompt


def test_reviewers_scoring_words_match_the_thresholds() -> None:
    """The personas say 6 is usable and safety passes at 8; the code must agree."""
    assert art.PASS_MIN == qc.PASS_MIN == 6.0
    assert qc.SAFETY_MIN == 8.0
    for code in ("ART_REVIEWER", "CREATIVE_QC"):
        assert "below 6 only" in " ".join(personas.STUDIO_PERSONAS[code].standards)
    assert "8 or more" in " ".join(personas.STUDIO_PERSONAS["SAFETY"].standards)


def test_guidance_lines() -> None:
    lines = project_guidance.guidance("HEAD_WRITER", "Music Video", "photoreal")
    assert lines[0] == "For this kind of production (a music video, lifelike):"
    for code in ("HEAD_WRITER", "SCREENWRITER", "DIALOGUE", "HOOK_WRITER"):
        assert f"- {project_guidance.TYPE_GUIDANCE[code]['music_video']}" in lines
    # The general line for "other" is given once, not once per covered role.
    other = project_guidance.guidance("HEAD_WRITER", "other")
    assert other[1:] == [f"- {project_guidance.OTHER_GUIDANCE}"]
    assert project_guidance.guidance("DIRECTOR") == []
    assert project_guidance.guidance("NOBODY", "ad", "animation") == []


def _prompts(brief) -> dict[str, list[str]]:
    job = shoot.ReferenceJob("character", "Mara", "a lantern maker")
    return {
        "DIRECTOR": [
            direction.build_director_prompt(brief),
            final_review.build_director_prompt(brief, [], None, None, frames=[]),
        ],
        "STORYBOARD": [comic.build_prompt(brief, [{"id": "s1", "duration_s": 5}], ["s1"])],
        "PRODUCTION_DESIGNER": [direction.build_designer_prompt(brief, None)],
        "AUDIENCE": [direction.build_audience_prompt(brief)],
        "RESEARCHER": [direction.build_research_prompt(brief)],
        "HEAD_WRITER": [
            script.build_writer_prompt(brief),
            episode.build_outline_prompt(brief),
            feature.build_act_outline_prompt(brief),
        ],
        "SCRIPT_EDITOR": [script.build_editor_prompt(brief, [], [])],
        "ART_REVIEWER": [art.build_review_prompt(job, brief, mime="image/png", b64="AA")],
        "CREATIVE_QC": [qc.build_review_prompt(brief, {"id": "s1"}, frames=[], references=[])],
        "SOUND_EFFECTS": [
            spotting.build_prompt(brief, {"id": "s1"}, start_s=0, end_s=4, frames=[])
        ],
        "MIX_REVIEWER": [final_review.build_mix_prompt(brief, [], {}, frames=[])],
        "PRODUCER": [
            producer.build_producer_prompt(
                message="hi", history=[], brief=brief.to_dict(), issues=[]
            )
        ],
        "CONTINUITY": [
            flow.build_plan_prompt(brief, []),
            flow.build_check_prompt(brief, [], {}, {}, {}),
        ],
        "LEGAL": [studio_intake._rights_prompt("text", brief.content_type)],
        "DP": [studio_generation._rewrite_prompt_text("a shot", "refused", brief.visual_style)],
    }


@pytest.mark.parametrize(
    ("content_type", "visual_style"),
    list(itertools.product(brief_rules.CONTENT_TYPES, brief_rules.VISUAL_STYLES)),
)
def test_every_model_role_gets_its_guidance(content_type: str, visual_style: str) -> None:
    prompts = _prompts(_brief(content_type, visual_style))
    assert set(prompts) == roster._MODEL_ROLES
    for code, texts in prompts.items():
        # Legal reads text, not pictures; a refused prompt only carries its look.
        kind = "" if code == "DP" else content_type
        style = "" if code == "LEGAL" else visual_style
        expected = "\n".join(project_guidance.guidance(code, kind, style))
        assert expected
        for text in texts:
            assert expected in text, code
            assert not llm_safety.check_outbound_prompt(text, code)


def test_the_producer_gets_no_guidance_before_the_type_is_known() -> None:
    prompt = producer.build_producer_prompt(message="hi", history=[], brief={}, issues=[])
    assert "For this kind of production" not in prompt


def test_the_profile_shows_the_whole_persona() -> None:
    agent = roster.get_studio_agent("STUDIO-24-COMPOSER")
    profile = agent_personas.build_agent_persona_profile(
        agent, protocols=[], llm_recommendation={}, data_systems=[]
    )
    persona = personas.STUDIO_PERSONAS["COMPOSER"]
    assert profile["quality_standards"] == list(persona.standards)
    assert profile["avoid"] == list(persona.avoid)
    assert {g["key"] for g in profile["project_guidance"]} == set(brief_rules.CONTENT_TYPES)
    director = project_guidance.role_guidance("DIRECTOR")
    assert {g["kind"] for g in director} == {"type", "style"}


def test_the_rules_every_role_shares_are_not_repeated_in_a_persona() -> None:
    text = " ".join(
        item
        for p in personas.STUDIO_PERSONAS.values()
        for name in LISTS
        for item in getattr(p, name)
    )
    assert not any(rule in text for rule in personas.STUDIO_RULES)
    assert not re.search(r"Refined-IR|OWASP|SBOM|mission", text)
