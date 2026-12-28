"""Tests for the theStudio domain layer (orchestrator.studio)."""

from __future__ import annotations

import pytest
from orchestrator.studio import brief as brief_mod
from orchestrator.studio import cost, platform_specs, production_tiers, roster, shots
from orchestrator.studio.media_providers import (
    DryRunProvider,
    MediaKind,
    MediaProviderRegistry,
    MediaRequest,
    dry_run_registry,
)

# --- roster -----------------------------------------------------------------


def test_roster_ids_and_indexes_are_unique_and_ordered():
    ids = [a.agent_id for a in roster.STUDIO_ROSTER]
    assert len(ids) == len(set(ids)) == 38
    assert [a.index for a in roster.STUDIO_ROSTER] == list(range(1, 39))
    assert all(i.startswith("STUDIO-") for i in ids)


def test_every_department_has_one_head_and_one_reviewer():
    for dept in roster.DEPARTMENTS:
        members = roster.agents_in_department(dept)
        assert sum(a.category == "pod_manager" for a in members) == 1
        assert sum(a.category == "pod_audit" for a in members) == 1
        assert any(a.category == "specialist" for a in members)
        assert roster.department_head(dept).pod == dept
        assert roster.department_reviewer(dept).pod == dept


def test_department_lookup_rejects_unknown_department():
    with pytest.raises(KeyError):
        roster.department_head("Catering")
    with pytest.raises(KeyError):
        roster.department_reviewer("Catering")


def test_studio_roles_have_synthesized_heartbeats():
    # Studio roles are in-process model calls, not pod-worker containers.
    for agent in roster.STUDIO_ROSTER:
        assert agent.runtime_class == "synthesized_heartbeat"


def test_shot_routing_by_style_with_fallback():
    assert roster.shot_specialist_for_style("Photoreal").agent_id == "STUDIO-16-SHOT-PHOTOREAL"
    assert roster.shot_specialist_for_style("animation").agent_id == "STUDIO-18-SHOT-ANIMATION"
    assert roster.shot_specialist_for_style("watercolor").agent_id == "STUDIO-17-SHOT-STYLIZED"
    assert roster.get_studio_agent("STUDIO-02-DIRECTOR").category == "executive"


# --- production tiers ---------------------------------------------------------


@pytest.mark.parametrize(
    ("runtime", "tier"),
    [
        (0, "short"),
        (10, "short"),
        (65, "short"),
        (120, "short"),
        (180, "episode"),
        (900, "episode"),
        (1800, "feature"),
        (5400, "feature"),
    ],
)
def test_tier_for_runtime(runtime, tier):
    assert production_tiers.tier_for_runtime(runtime) == tier


def test_tier_resolution_order_and_aliases():
    assert production_tiers.normalize_tier("Movie") == "feature"
    assert production_tiers.normalize_tier("") is None
    assert production_tiers.normalize_tier("trailer") is None
    assert production_tiers.resolve_tier(explicit="episode", runtime_s=60) == "episode"
    assert production_tiers.resolve_tier(runtime_s=60, text="feature film") == "short"
    assert production_tiers.resolve_tier(text="a full-length film about rivers") == "feature"
    assert production_tiers.resolve_tier(text="a web series pilot") == "episode"
    assert production_tiers.resolve_tier(text="a TikTok about cats") == "short"
    assert production_tiers.resolve_tier(text="something") == "short"


def test_tier_question_matches_pm_chat_shape():
    q = production_tiers.tier_clarifying_question()
    assert set(q) == {"id", "question", "recommended_default", "options", "impact"}
    assert q["recommended_default"] in q["options"]


# --- platform specs -----------------------------------------------------------


def test_platform_aliases_and_ratios():
    assert platform_specs.get_platform_spec("Shorts").key == "youtube_shorts"
    assert platform_specs.get_platform_spec("fb").aspect_ratio == "16:9"
    assert platform_specs.aspect_ratios_for(["tiktok", "reels", "youtube"]) == ["9:16", "16:9"]
    with pytest.raises(KeyError):
        platform_specs.get_platform_spec("myspace")


def test_platform_overrides_only_apply_known_fields():
    spec = platform_specs.get_platform_spec("tiktok", overrides={"max_duration_s": 600, "bogus": 1})
    assert spec.max_duration_s == 600


def test_check_master_passes_and_reports_each_problem():
    assert (
        platform_specs.check_master(
            "tiktok",
            width=1080,
            height=1920,
            duration_s=90,
            fps=30,
            integrated_lufs=-14.3,
            has_captions=True,
        )
        == []
    )
    issues = platform_specs.check_master(
        "tiktok",
        width=1920,
        height=1080,
        duration_s=0,
        fps=24,
        integrated_lufs=-20,
        has_captions=False,
    )
    assert len(issues) == 5
    capped = platform_specs.PLATFORM_SPECS["youtube"].__class__(
        "x", "X", "16:9", 1920, 1080, max_duration_s=60
    )
    platform_specs.PLATFORM_SPECS["test_capped"] = capped
    try:
        long = platform_specs.check_master("test_capped", width=1920, height=1080, duration_s=61)
        assert long and "exceeds" in long[0]
    finally:
        del platform_specs.PLATFORM_SPECS["test_capped"]


# --- brief --------------------------------------------------------------------


def _raw_brief(**extra):
    raw = {
        "title": "Paper Moon",
        "logline": "A paper boat sails a flooded city to find its maker.",
        "target_runtime_s": 90,
        "visual_style": "animation",
        "content_type": "narrative",
        "characters": [{"name": "Boat", "description": "a folded paper boat"}, "Girl"],
        "locations": ["flooded city"],
        "budget_cap_usd": "40",
    }
    raw.update(extra)
    return raw


def test_normalize_brief_happy_path_and_defaults():
    brief, issues = brief_mod.normalize_brief(_raw_brief())
    assert issues == []
    assert brief.tier == "short"
    assert brief.aspect_ratios == ["9:16", "16:9"]
    assert [c.name for c in brief.characters] == ["Boat", "Girl"]
    assert brief.budget_cap_usd == 40.0
    assert brief.content_rules[: len(brief_mod.DEFAULT_CONTENT_RULES)] == list(
        brief_mod.DEFAULT_CONTENT_RULES
    )
    assert "Captions file (SRT)" in brief.deliverables
    assert brief.locked is False


def test_normalize_brief_reports_missing_and_bad_fields():
    brief, issues = brief_mod.normalize_brief(
        {
            "target_runtime_s": "abc",
            "platforms": ["myspace"],
            "budget_cap_usd": "lots",
            "content_type": "opera",
            "content_rules": ["No spiders"],
        }
    )
    text = " ".join(issues)
    assert "title" in text and "logline" in text and "runtime" in text
    assert "myspace" in text and "budget" in text
    assert brief.content_type == "narrative"
    assert brief.platforms == list(brief_mod.DEFAULT_PLATFORMS)
    assert "No spiders" in brief.content_rules


def test_brief_flags_tier_runtime_mismatch():
    _, issues = brief_mod.normalize_brief(_raw_brief(tier="feature"))
    assert any("does not fit" in i for i in issues)


def test_rights_screen_flags_real_people_and_protected_material():
    _, issues = brief_mod.normalize_brief(
        _raw_brief(synopsis="Use real footage of a celebrity and the official soundtrack.")
    )
    assert len(issues) == 2
    _, clean = brief_mod.normalize_brief(_raw_brief(synopsis="The voice of the narrator is warm."))
    assert clean == []


def test_lock_requires_no_issues_and_approved_cost():
    brief, issues = brief_mod.normalize_brief(_raw_brief())
    with pytest.raises(ValueError):
        brief_mod.lock_brief(brief, ["open question"], cost_approved=True)
    with pytest.raises(ValueError):
        brief_mod.lock_brief(brief, issues, cost_approved=False)
    assert brief_mod.lock_brief(brief, issues, cost_approved=True).locked is True


# --- shots ----------------------------------------------------------


def _scenes():
    return [
        shots.Scene(
            "s1",
            "Flood",
            [
                shots.Shot(
                    "1A", "s1", "Boat drifts", 6, characters=["Boat"], location="flooded city"
                ),
                shots.Shot(
                    "1B",
                    "s1",
                    "Wide of city",
                    5,
                    location="flooded city",
                    narration="The city went under in a night.",
                ),
            ],
        ),
        shots.Scene(
            "s2",
            "Reunion",
            [
                shots.Shot(
                    "2A",
                    "s2",
                    "Girl finds boat",
                    8,
                    characters=["Girl", "Boat"],
                    dialogue="There you are.",
                ),
            ],
        ),
    ]


def test_runtime_checks():
    assert shots.total_runtime_s(_scenes()) == 19
    assert shots.runtime_issues(_scenes(), 20) == []
    assert shots.runtime_issues(_scenes(), 90)
    assert shots.runtime_issues(_scenes(), 0) == []
    assert shots.slug("  !!! ") == "item"


# --- cost ---------------------------------------------------------------------


def test_cost_estimate_lines_and_budget_gate():
    rates = cost.Rates.from_mapping(
        {
            "video_per_second": 0.5,
            "image_per_item": 0.1,
            "voice_per_second": 0.02,
            "music_per_second": 0.01,
            "llm_flat": 1,
            "unknown": 9,
        }
    )
    est = cost.estimate_production_cost(_scenes(), rates, reference_images=3)
    assert est.shots == 3 and est.runtime_s == 19
    no_refs = cost.estimate_production_cost(_scenes(), rates)
    assert (
        no_refs.lines["video"]
        == est.lines["video"]
        == pytest.approx(
            sum(cost.billed_clip_seconds(s.duration_s) for sc in _scenes() for s in sc.shots)
            * 0.5
            * 1.5
        )
    )
    # Only narration is synthesized; dialogue comes with the clip.
    assert est.lines["voice"] == pytest.approx(5 * 0.02, abs=0.01)
    assert est.total_usd == pytest.approx(sum(est.lines.values()))
    assert cost.check_budget(est, 100) == []
    assert "exceeds" in cost.check_budget(est, 1)[0]
    assert cost.check_budget(est, None)
    assert cost.estimate_production_cost(_scenes(), rates, music_runtime_s=0).lines["music"] == 0


# --- media providers ----------------------------------------------------------


@pytest.mark.asyncio
async def test_dry_run_registry_generates_deterministic_placeholders():
    registry = dry_run_registry()
    assert registry.configured_kinds() == sorted(MediaKind)
    req = MediaRequest(MediaKind.VIDEO, "boat drifts", duration_s=6, seed=7)
    first = await registry.generate(req)
    second = await registry.generate(req)
    assert first.asset_uri == second.asset_uri and first.asset_uri.endswith(".mp4")
    assert first.metadata["dry_run"] is True
    voice = await registry.generate(MediaRequest(MediaKind.VOICE, "hello"))
    assert voice.asset_uri.endswith(".wav")


def test_registry_fails_closed_and_checks_kinds():
    registry = MediaProviderRegistry()
    with pytest.raises(LookupError):
        registry.provider_for(MediaKind.MUSIC)
    image_only = DryRunProvider(kinds=frozenset({MediaKind.IMAGE}), cost_per_item_usd=0.04)
    with pytest.raises(ValueError):
        registry.register(image_only, kinds=[MediaKind.VIDEO])
    registry.register(image_only)
    assert registry.estimate(MediaRequest(MediaKind.IMAGE, "sheet")) == 0.04
    priced = DryRunProvider(cost_per_second_usd=0.25)
    assert priced.estimate_cost(MediaRequest(MediaKind.VIDEO, "x", duration_s=4)) == 1.0
