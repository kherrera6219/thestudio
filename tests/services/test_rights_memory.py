"""Legal reads each sentence once before the filming, and looks at the finished film."""

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

gen = importlib.import_module("orchestrator.studio_generation")
intake = importlib.import_module("orchestrator.studio_intake")
memory = importlib.import_module("orchestrator.studio.rights_memory")
rights = importlib.import_module("orchestrator.studio.rights")
final = importlib.import_module("orchestrator.studio.final_review")
brief_mod = importlib.import_module("orchestrator.studio.brief")
config = importlib.import_module("orchestrator.llm_delegation.config")


class _Legal:
    def __init__(self, *flags: dict) -> None:
        self.read: list[str] = []
        self.levels: list[str] = []
        self.flags = list(flags)

    async def __call__(self, _agent, prompt, _about):
        self.read.append(prompt.split("MATERIAL:\n")[1].split("\n\nReturn only")[0])
        self.levels.append(config.current_thinking_level.get())
        return {"flags": self.flags}, "gemini/test"


def _review(prompt: str):
    return asyncio.run(gen.review_prompt(prompt))


def _read_script(text: str) -> None:
    asyncio.run(
        intake.review_text_rights(
            text, digest=rights.text_digest(text), phrase_flags=[], call_context="script"
        )
    )


def test_an_order_is_read_only_for_what_is_new_in_it(monkeypatch) -> None:
    legal = _Legal()
    monkeypatch.setattr(intake, "_call_json", legal)
    _read_script("A tabby cat throws the ball.\n    camera: slow push in\nPip: a red robot")
    order = "A tabby cat throws the ball. Camera: slow push in. Characters: Pip (a red robot)"
    first = _review(order)
    assert first.clear and legal.read[1:] == ["Characters"]
    again = _review(order)
    assert again.clear and again.model == gen.READ_BEFORE and len(legal.read) == 2
    # A note from the client was never read, so it is, and nothing else with it.
    noted = _review(order + ". The client asks: put a Zappo sneaker on him")
    assert noted.clear and legal.read[2:] == ["The client asks. put a Zappo sneaker on him"]
    assert legal.levels == ["", "low", "low"]


def test_what_was_flagged_or_not_read_is_never_remembered(monkeypatch) -> None:
    flagged = _Legal({"kind": "brand", "name": "Zappo", "reason": "a shoe brand"})
    monkeypatch.setattr(intake, "_call_json", flagged)
    _read_script("He wears Zappo shoes")
    assert memory.unread("He wears Zappo shoes")
    assert _review("He wears Zappo shoes").flags

    async def silent(*_args):
        return None, ""

    monkeypatch.setattr(intake, "_call_json", silent)
    _read_script("A quiet street")
    assert memory.unread("A quiet street") == "A quiet street"
    # The phrase screen reads all of an order, also what was read before.
    memory.remember("in the style of a famous director, real footage")
    assert not _review("in the style of a famous director, real footage").clear


def test_a_restart_brings_back_only_reviews_of_the_same_text() -> None:
    plan = [
        {
            "id": "s1",
            "title": "One",
            "shots": [{"id": "a", "duration_s": 3, "description": "A cat leaps"}],
        }
    ]
    text = gen.script.script_text(gen.parse_shot_plan(plan))
    kept = rights.RightsReview(rights.text_digest(text), rights.CHECKED_BY_MODEL).to_dict()
    production = {"brief": {}, "metadata": {"script": {"rights_review": kept}}}
    changed = [{**plan[0], "shots": [{"id": "a", "duration_s": 3, "description": "A dog leaps"}]}]
    gen.recall_reviews(production, changed)
    assert memory.unread("A dog leaps")
    gen.recall_reviews(production, plan)
    assert not memory.unread("A cat leaps")


def test_legal_looks_at_the_finished_film() -> None:
    brief, _ = brief_mod.normalize_brief({"title": "T", "logline": "Cats play"})
    prompt = final.build_legal_prompt(brief, frames=[{"at_s": 2, "b64": "AA=="}])
    assert "swoosh" in prompt and "Frame at 2s" in prompt
    seen = final.parse_legal({"flags": [{"kind": "brand", "name": "a swoosh", "reason": "2 s"}]})
    assert not seen["clear"] and seen["flags"][0]["name"] == "a swoosh"
    assert final.parse_legal({"flags": []})["clear"] and final.parse_legal(None) is None
