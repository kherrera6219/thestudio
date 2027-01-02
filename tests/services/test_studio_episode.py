"""theStudio build-out PR 12: episodes written in chapters, chapter markers, cutdowns, thumbnails."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "render-worker"))
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

episode = importlib.import_module("orchestrator.studio.episode")
edit = importlib.import_module("orchestrator.studio.edit")
brief_mod = importlib.import_module("orchestrator.studio.brief")
records = importlib.import_module("orchestrator.studio.production_records")
mp = importlib.import_module("orchestrator.studio.media_providers")
sp = importlib.import_module("orchestrator.storage_productions")
storage_assets = importlib.import_module("orchestrator.storage_assets")
storage_shots = importlib.import_module("orchestrator.storage_shots")
writing = importlib.import_module("orchestrator.studio_writing")
package = importlib.import_module("orchestrator.studio_package")
render = importlib.import_module("orchestrator.studio_render")
studio_qc = importlib.import_module("orchestrator.studio_qc")
llm = importlib.import_module("orchestrator.llm_delegation")
timeline = importlib.import_module("render_worker.timeline")
sidecars = importlib.import_module("render_worker.sidecars")
measure = importlib.import_module("render_worker.measure")
worker = importlib.import_module("render_worker.main")

from test_studio_productions import GOOD_BRIEF, client, db, pg_dsn  # noqa: F401
from test_studio_qc import _Studio
from test_studio_render import _b64, _worker_client, media, needs_ffmpeg  # noqa: F401
from test_studio_shoot import _Provider, _registry, storage  # noqa: F401

EPISODE = {
    **GOOD_BRIEF,
    "tier": "episode",
    "target_runtime_s": 300,
    "synopsis": "Pip is launched. Pip drifts past lamps. Pip meets a gull. Pip finds the workshop.",
    "platforms": ["youtube"],
}


def _brief(**overrides):
    return brief_mod.normalize_brief({"title": "Paper Boat", **EPISODE, **overrides})[0]


def _item(sid: str, seconds: float, dialogue: str = "") -> edit.CutItem:
    return edit.CutItem(
        shot_id=sid,
        asset_id=f"a-{sid}",
        uri=f"s3://b/{sid}.mp4",
        duration_s=seconds,
        dialogue=dialogue,
    )


# ---------------------------------------------------------------------------
# Outline and chapter-by-chapter writing (pure)
# ---------------------------------------------------------------------------


def test_uses_chapters_and_counts() -> None:
    assert episode.uses_chapters(_brief())
    assert not episode.uses_chapters(_brief(tier="short", target_runtime_s=90))
    assert episode.chapter_count(300) == 3 and episode.chapter_count(1800) == 12
    assert episode.chapter_count(0) == episode.MIN_CHAPTERS
    assert episode.chapter_count(10**6) == episode.MAX_CHAPTERS


def test_outline_prompt_parse_and_fallback() -> None:
    prompt = episode.build_outline_prompt(_brief())
    assert "about 3 chapters" in prompt and "300 seconds" in prompt and '"chapters"' in prompt
    parsed = episode.parse_outline(
        {
            "chapters": [
                {"title": "  The   launch ", "summary": "Pip sets off", "runtime_s": 100},
                {"title": "Lamps", "runtime_s": "oops"},
                {"title": "Home", "runtime_s": 100},
                {"summary": "no title"},
            ]
        },
        300,
    )
    assert [c.title for c in parsed] == ["The launch", "Lamps", "Home"]
    assert sum(c.runtime_s for c in parsed) == pytest.approx(300)
    assert parsed[1].runtime_s == 0  # an unusable runtime gets no share
    even = episode.parse_outline([{"title": "a"}, {"title": "b"}, {"title": "c"}], 90)
    assert [c.runtime_s for c in even] == [30, 30, 30]
    assert episode.parse_outline({"chapters": [{"title": "a"}]}, 90) is None
    assert episode.parse_outline("nope", 90) is None
    fallback = episode.fallback_outline(_brief())
    assert [c.title for c in fallback] == ["Opening", "Part 2", "Ending"]
    assert (
        fallback[0].summary.startswith("Hook:") and fallback[-1].summary == "Pip finds the workshop"
    )
    plain = episode.fallback_outline(_brief(synopsis="", target_runtime_s=600))
    assert len(plain) == 4 and "Part 2 of:" in plain[1].summary and plain[0].to_dict()["title"]


def test_chapter_brief_context_and_tags() -> None:
    outline = episode.fallback_outline(_brief())
    sub = episode.chapter_brief(_brief(), outline[1])
    assert sub.target_runtime_s == 100 and sub.synopsis.startswith("Part 2:")
    context = episode.chapter_context(outline, 1)
    assert "chapter 2 of 3" in context[0] and "3. Ending" in context[1]
    tagged = episode.tag_chapter(
        [{"title": "x", "shots": [{"description": "d"}, "junk"]}], 1, "Lamps"
    )
    assert tagged[0]["id"] == "c02-sc01" and tagged[0]["chapter"] == "Lamps"
    assert [s["id"] for s in tagged[0]["shots"]] == ["c02-sc01-sh01"]


def _chapter_script(seconds: float) -> dict:
    return {
        "scenes": [
            {
                "title": "Beat",
                "shots": [
                    {
                        "description": f"Pip moment {i}",
                        "duration_s": seconds / 10,
                        "style": "animation",
                        "characters": ["Pip"],
                        "location": "flooded street",
                    }
                    for i in range(10)
                ],
            }
        ]
    }


def test_write_script_outlines_then_writes_each_chapter(monkeypatch) -> None:
    calls = []

    async def fake(**kwargs):
        calls.append(kwargs)
        if kwargs["call_context"] == "studio episode outline":
            return (
                {
                    "chapters": [
                        {"title": t, "summary": t, "runtime_s": 100}
                        for t in ("Launch", "Lamps", "Home")
                    ]
                },
                "gemini",
                "g",
                "r",
            )
        if kwargs["agent_id"] == writing.HEAD_WRITER_AGENT_ID:
            return _chapter_script(100), "gemini", "g", "r"
        return {"approved": True, "notes": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", fake)
    result = asyncio.run(writing.write_script({"title": "Paper Boat", **EPISODE}))
    assert result.review.approved and result.source == "model" and result.outline_source == "model"
    assert [c["title"] for c in result.outline] == ["Launch", "Lamps", "Home"]
    assert [s.chapter for s in result.scenes] == ["Launch", "Lamps", "Home"]
    assert result.scenes[2].shots[0].id == "c03-sc01-sh01"
    writer_prompts = [c["prompt"] for c in calls if c["call_context"] == "studio script writing"]
    assert len(writer_prompts) == 3 and "chapter 3 of 3" in writer_prompts[2]
    assert result.raw_scenes[0]["chapter"] == "Launch"
    total = sum(s.duration_s for scene in result.scenes for s in scene.shots)
    assert abs(total - 300) <= 30


def test_write_script_episode_falls_back_per_chapter(monkeypatch) -> None:
    async def fail(**_kwargs):
        raise RuntimeError("no key")

    monkeypatch.setattr(llm, "_call_with_agent_system", fail)
    result = asyncio.run(writing.write_script({"title": "Paper Boat", **EPISODE}))
    assert result.source == "fallback" and result.outline_source == "fallback"
    assert {s.chapter for s in result.scenes} == {"Opening", "Part 2", "Ending"}

    async def mixed(**kwargs):
        if kwargs["call_context"] == "studio script writing" and "chapter 1 of" in kwargs["prompt"]:
            return _chapter_script(100), "gemini", "g", "r"
        if kwargs["agent_id"] == writing.SCRIPT_EDITOR_AGENT_ID:
            return {"approved": True}, "gemini", "g", "r"
        return None, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", mixed)
    assert asyncio.run(writing.write_script({"title": "Paper Boat", **EPISODE})).source == "mixed"


def test_plan_keeps_chapters_and_vfx() -> None:
    scenes = records.parse_shot_plan(
        [
            {
                "id": "c1",
                "title": "T",
                "chapter": " Launch ",
                "shots": [{"id": "s1", "description": "d", "duration_s": 4, "vfx": True}],
            }
        ]
    )
    assert scenes[0].chapter == "Launch"
    assert records.scene_rows("p", scenes)[0][-1] == {"chapter": "Launch"}
    raw = writing._scenes_to_raw(scenes)
    assert raw[0]["chapter"] == "Launch" and raw[0]["shots"][0]["vfx"] is True


# ---------------------------------------------------------------------------
# Chapters, cutdowns and the thumbnail (pure)
# ---------------------------------------------------------------------------

PLAN = [
    {
        "id": "a",
        "title": "Scene A",
        "chapter": "Launch",
        "shots": [
            {"id": "s1", "description": "launch", "metadata": {"qc": {"overall": 6}}},
            {"id": "s2", "description": "drift", "metadata": {"qc": {"overall": 9}}},
        ],
    },
    {"id": "b", "title": "Scene B", "chapter": "Launch", "shots": [{"id": "s3"}]},
    {
        "id": "c",
        "title": "Lamps",
        "shots": [{"id": "s4", "description": "lamps", "metadata": {"qc": {"overall": 8}}}],
    },
    {"id": "d", "title": "Gull", "shots": [{"id": "s5", "status": "rejected"}]},
    {"id": "e", "title": "Home", "shots": [{"id": "s6", "description": "home"}]},
]


def test_chapters_for_cut_and_youtube_rules() -> None:
    cut = edit.Cut(
        items=[
            _item("s1", 20),
            _item("s2", 20),
            _item("s3", 5),
            _item("s4", 4),
            _item("s6", 30),
            _item("ghost", 3),
        ]
    )
    chapters = episode.chapters_for_cut(PLAN, cut)
    assert [(c.title, c.start_s, c.duration_s) for c in chapters] == [
        ("Launch", 0, 45),
        ("Lamps", 45, 4),
        ("Home", 49, 33),
    ]
    assert chapters[0].shot_ids == ("s1", "s2", "s3")
    assert episode.chapter_issues(chapters) == ["shorter than 10 s: Lamps"]
    merged = episode.youtube_chapters(chapters)
    assert [(c.title, c.duration_s) for c in merged] == [("Launch", 45), ("Lamps", 37)]
    assert "2 chapter(s)" in episode.chapter_issues(merged)[0]
    tail = episode.youtube_chapters([episode.Chapter("A", 0, 30), episode.Chapter("B", 30, 4)])
    assert [(c.title, c.duration_s) for c in tail] == [("A", 34)]
    assert episode.chapter_lines(merged) == "0:00 Launch\n0:45 Lamps"
    assert episode.timestamp(3725) == "1:02:05" and episode.timestamp(-1) == "0:00"
    assert episode.chapter_issues([episode.Chapter("A", 5, 30)])[1].startswith("the first")
    assert episode.render_markers(merged)[1] == {"start_s": 45, "title": "Lamps"}
    assert merged[0].to_dict()["timestamp"] == "0:00"
    orphan = episode.chapters_for_cut([], edit.Cut(items=[_item("x", 2)]))
    assert orphan[0].title == "Opening"


def test_plan_cutdowns() -> None:
    cut = edit.Cut(
        items=[
            _item("s1", 30),
            _item("s2", 25),
            _item("s3", 10),
            _item("s4", 20),
            _item("s6", 30, "Home at last."),
        ]
    )
    downs = episode.plan_cutdowns(PLAN, cut)
    teaser, highlights = downs
    assert teaser.key == "cutdown-1" and teaser.cut.duration_s == 60
    assert [i.shot_id for i in teaser.cut.items] == ["s1", "s2", "s3"]
    assert teaser.cut.items[-1].duration_s == 5  # trimmed to fit
    # The best-scored shots not in the teaser, back in story order.
    assert [i.shot_id for i in highlights.cut.items] == ["s4", "s6"]
    assert highlights.to_dict()["duration_s"] == 50
    three = episode.plan_cutdowns(PLAN, cut, count=3)
    assert three[2].key == "cutdown-3"
    assert episode.plan_cutdowns(PLAN, edit.Cut(items=[_item("s1", 5)])) == []
    assert episode.plan_cutdowns(PLAN, cut, count=0) == []
    reused = episode.plan_cutdowns(PLAN, edit.Cut(items=[_item("s1", 40)]), max_s=60)
    assert [c.cut.duration_s for c in reused] == [40, 40]


def test_thumbnail_shot_and_prompt() -> None:
    assert episode.thumbnail_shot(PLAN)["id"] == "s2"
    assert episode.thumbnail_shot([{"shots": [{"id": "x"}, {"id": "y"}]}])["id"] == "x"
    assert episode.thumbnail_shot([{"shots": [{"id": "r", "status": "rejected"}]}]) is None
    prompt = episode.thumbnail_prompt(_brief(), PLAN[0]["shots"][1])
    assert "drift" in prompt and "No text" in prompt and "Pip" in prompt
    assert _brief().logline in episode.thumbnail_prompt(_brief(characters=[]), None)


# ---------------------------------------------------------------------------
# Chapter markers in the render worker
# ---------------------------------------------------------------------------


def _spec(**extra):
    return {
        "width": 320,
        "height": 180,
        "fps": 24,
        "clips": [
            {"name": "a.png", "duration_s": 3, "still": True},
            {"name": "b.png", "duration_s": 3, "still": True},
        ],
        **extra,
    }


def test_timeline_parses_and_writes_chapters() -> None:
    spec = timeline.parse_spec(
        _spec(chapters=[{"start_s": 0, "title": "Open; = #1\x07"}, {"start_s": 3, "title": ""}])
    )
    assert spec.chapters[0].title == "Open; = #1" and spec.chapters[1].title == "Chapter 2"
    doc = sidecars.ffmetadata(spec.chapters, spec.duration_s)
    assert doc.startswith(";FFMETADATA1\n") and "title=Open\\; \\= \\#1" in doc
    assert "START=3000" in doc and doc.rstrip().endswith("title=Chapter 2")
    argv = timeline.build_command(
        spec, inputs_dir="in", output_path="o.mp4", chapters_path="ch.txt"
    )
    assert argv[argv.index("-map_chapters") + 1] == str(argv.count("-i") - 1)
    plain = timeline.build_command(
        timeline.parse_spec(_spec()), inputs_dir="in", output_path="o.mp4"
    )
    assert plain[plain.index("-map_chapters") + 1] == "-1"
    for bad in (
        [{"start_s": 1}, {"start_s": 1}],
        [{"start_s": 9}],
        "x",
        [1],
        [{"start_s": 0}] * 201,
    ):
        with pytest.raises(timeline.SpecError):
            timeline.parse_spec(_spec(chapters=bad))
    assert measure.parse_probe('{"chapters": [{"start_time": "1.5", "tags": {"title": "A"}}]}')[
        "chapters"
    ] == [{"start_s": 1.5, "title": "A"}]


@needs_ffmpeg
def test_worker_embeds_chapters(media) -> None:
    api = TestClient(worker.app)
    spec = {
        "width": 320,
        "height": 180,
        "fps": 24,
        "clips": [
            {"name": "frame.png", "duration_s": 2, "still": True},
            {"name": "silent.mp4", "duration_s": 2},
        ],
        "music": {"name": "score.wav"},
        "chapters": [{"start_s": 0, "title": "Open"}, {"start_s": 2, "title": "Close"}],
    }
    inputs = {n: _b64(media[n]) for n in ("frame.png", "silent.mp4", "score.wav")}
    out = api.post("/render", json={"spec": spec, "inputs": inputs})
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["chapters"] == 2
    assert body["measurements"]["chapters"] == [
        {"start_s": 0, "title": "Open"},
        {"start_s": 2, "title": "Close"},
    ]


# ---------------------------------------------------------------------------
# Rendering and packaging an episode against PostgreSQL
# ---------------------------------------------------------------------------

EP_PLAN = [
    {
        "id": f"sc{n}",
        "title": f"Scene {n}",
        "chapter": title,
        "shots": [
            {
                "id": f"s{n}",
                "description": f"Pip {title.lower()}",
                "duration_s": 10.5,
                "characters": ["Pip"],
                "location": "flooded street",
            }
        ],
    }
    for n, title in enumerate(("Launch", "Lamps", "Home"))
]


def _episode(storage, frame: bytes, *, frames: bool = True) -> str:
    pid = sp.create_production(None, title="Paper Boat", brief=dict(EPISODE))["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=20)
    storage_shots.replace_shot_plan(None, pid, EP_PLAN)
    sp.update_production(None, pid, status="in_production")
    if frames:
        for n in range(3):
            key = f"productions/{pid}/image/s{n}.png"
            storage[key] = frame
            storage_assets.record_asset(
                None,
                pid,
                kind="image",
                uri=f"s3://studio/{key}",
                role="storyboard",
                shot_plan_id=f"s{n}",
                mime_type="image/png",
                provider="gemini",
                model="imagen",
            )
    return pid


@needs_ffmpeg
def test_run_render_episode_with_chapters_and_cutdowns(db, storage, media) -> None:
    pid = _episode(storage, media["frame.png"])
    key = f"productions/{pid}/music/score.wav"
    storage[key] = media["score.wav"]
    storage_assets.record_asset(
        None,
        pid,
        kind="music",
        uri=f"s3://studio/{key}",
        role="music",
        mime_type="audio/wav",
        provider="gemini",
        model="lyria",
    )
    assert [s["chapter"] for s in storage_shots.get_shot_plan(None, pid)] == [
        "Launch",
        "Lamps",
        "Home",
    ]
    report = asyncio.run(render.run_render(None, pid, client=_worker_client()))
    assert report["status"] == "in_review", report
    assert [c["title"] for c in report["chapters"]] == ["Launch", "Lamps", "Home"]
    assert report["chapter_lines"] == "0:00 Launch\n0:10 Lamps\n0:21 Home"
    assert report["chapter_issues"] == []
    assert [c["role"] for c in report["cutdowns"]] == ["cutdown-1", "cutdown-2"]
    assert all(c["passed"] and c["aspect_ratio"] == "9:16" for c in report["cutdowns"])
    masters = {m["role"]: m for m in storage_assets.list_assets(None, pid, kind="master")}
    assert set(masters) == {"youtube", "cutdown-1", "cutdown-2"}
    assert len(masters["youtube"]["metadata"]["measurements"]["chapters"]) == 3
    assert masters["cutdown-1"]["metadata"]["cutdown"]["label"].startswith("Teaser")
    assert (masters["cutdown-2"]["width"], masters["cutdown-2"]["height"]) == (1080, 1920)


class _ChapterStudio(_Studio):
    """The fake render worker, echoing chapter markers back as measured."""

    async def render(self, payload):
        result = await super().render(payload)
        result["measurements"]["chapters"] = list(payload["spec"].get("chapters") or [])
        return result


def test_run_production_packages_an_episode(db, storage, monkeypatch) -> None:
    studio = _ChapterStudio()
    monkeypatch.setattr(llm, "_call_with_agent_system", studio.model)
    pid = sp.create_production(None, title="Paper Boat", brief=dict(EPISODE))["production_id"]
    sp.lock_production_brief(None, pid, cost_estimate_usd=5, cost_cap_usd=40)
    storage_shots.replace_shot_plan(
        None,
        pid,
        [
            {**scene, "shots": [{**s, "id": f"s{n}", "duration_s": 20} for s in scene["shots"]]}
            for n, scene in enumerate(EP_PLAN)
        ],
    )
    provider = _Provider()
    report = asyncio.run(
        studio_qc.run_production(None, pid, {}, registry=_registry(provider), client=studio)
    )
    assert report["status"] == "in_review", report
    assert report["thumbnail"]["status"] == "generated"
    assert [c["title"] for c in report["render"]["chapters"]] == ["Launch", "Lamps", "Home"]
    assert len(report["render"]["cutdowns"]) == 2 and studio.renders == 4  # with the draft
    thumbs = storage_assets.list_assets(None, pid, kind="image")
    thumb = next(a for a in thumbs if a["role"] == "thumbnail")
    request = next(r for r in provider.requests if "Thumbnail still" in r.prompt)
    assert request.aspect_ratio == "16:9" and request.options["reference_images"]
    assert thumb["metadata"]["source"] == "generated"
    again = asyncio.run(package.make_thumbnail(None, pid, {}, registry=_registry(provider)))
    assert again == {"status": "existing", "asset_id": thumb["asset_id"]}


def test_thumbnail_falls_back_to_a_storyboard_frame(db, storage, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("STUDIO_MEDIA_PROVIDER", raising=False)
    monkeypatch.setattr(llm, "_call_with_agent_system", _Studio().model)
    pid = _episode(storage, b"\x89PNG frame")
    made = asyncio.run(package.make_thumbnail(None, pid, {}))
    assert made["status"] == "storyboard" and "Gemini" in made["reason"]
    thumb = next(
        a for a in storage_assets.list_assets(None, pid, kind="image") if a["role"] == "thumbnail"
    )
    assert thumb["metadata"]["source"] == "storyboard" and thumb["shot_id"] == "s0"

    class _Refuses(_Provider):
        async def generate(self, request):
            raise mp.ProviderError("down")

    forced = asyncio.run(
        package.make_thumbnail(None, pid, {}, registry=_registry(_Refuses()), force=True)
    )
    assert forced["status"] == "storyboard" and "down" in forced["reason"]
    bare = _episode(storage, b"", frames=False)
    assert asyncio.run(package.make_thumbnail(None, bare, {}))["status"] == "missing"
    with pytest.raises(LookupError):
        asyncio.run(package.make_thumbnail(None, "missing", {}))
    capped = _episode(storage, b"\x89PNG frame")
    # The cap is 20; an expensive thumbnail is refused.
    expensive = asyncio.run(
        package.make_thumbnail(None, capped, {}, registry=_registry(_Provider(cost=500)))
    )
    assert expensive["status"] == "storyboard" and "cap" in expensive["reason"]


def test_thumbnail_prompt_refusal_falls_back(db, storage, monkeypatch) -> None:
    async def model(**kwargs):
        if kwargs["agent_id"] == "STUDIO-14-DP":
            return None, "gemini", "g", "r"  # no rewrite, so the refusal escalates
        return {"flags": []}, "gemini", "g", "r"

    monkeypatch.setattr(llm, "_call_with_agent_system", model)
    pid = _episode(storage, b"\x89PNG frame")
    made = asyncio.run(
        package.make_thumbnail(
            None, pid, {}, registry=_registry(_Provider(refuse=["Thumbnail still"]))
        )
    )
    assert made["status"] == "storyboard" and "refused" in made["reason"]


def test_episode_masters_report_missing_chapters(db, storage, monkeypatch) -> None:
    pid = _episode(storage, b"\x89PNG frame")
    studio = _Studio()  # does not echo chapters back
    report = asyncio.run(render.run_render(None, pid, client=studio))
    assert report["status"] == "failed_technical_check"
    youtube = report["masters"][0]
    assert any("chapter markers missing" in issue for issue in youtube["issues"])
