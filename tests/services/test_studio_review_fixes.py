"""Fixes from the 2026-12-20 code review: spend accuracy, one job per production,
interrupted jobs, and checks that hold instead of passing when their model fails."""
from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))
sys.path.insert(0, str(ROOT / "tests" / "services"))

mp = importlib.import_module("orchestrator.studio.media_providers")
cost = importlib.import_module("orchestrator.studio.cost")
gemini = importlib.import_module("orchestrator.studio.providers.gemini")
spend = importlib.import_module("orchestrator.storage_spend")
sp = importlib.import_module("orchestrator.storage_productions")
engine = importlib.import_module("orchestrator.studio_shoot")
gen = importlib.import_module("orchestrator.studio_generation")
rights = importlib.import_module("orchestrator.studio.rights")
providers = importlib.import_module("orchestrator.llm_delegation.providers")

from test_studio_productions import client, db, pg_dsn  # noqa: E402,F401
from test_studio_shoot import (  # noqa: E402,F401
    _locked,
    _Provider,
    _registry,
    legal_clear,
    storage,
)

routes = importlib.import_module("orchestrator.routes.productions")  # after orchestrator.main

RATES = cost.Rates(video_per_second=0.5)
REF = {"bytesBase64Encoded": "AA==", "mimeType": "image/png"}


# --- 1. Veo bills 8 s when reference images are sent ---------------------------


def test_veo_estimate_matches_the_billed_length() -> None:
    plain = mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="x", duration_s=4)
    with_refs = mp.MediaRequest(kind=mp.MediaKind.VIDEO, prompt="x", duration_s=4,
                                options={"reference_images": [REF]})
    assert gemini.video_seconds(plain) == 4 and gemini.video_seconds(with_refs) == 8
    provider = gemini.GeminiMediaProvider(mp.MediaKind.VIDEO, api_key="k", rates=RATES)
    assert provider.estimate_cost(plain) == pytest.approx(2.0)
    assert provider.estimate_cost(with_refs) == pytest.approx(4.0)


def test_shot_list_estimate_prices_billed_clip_lengths() -> None:
    assert cost.billed_clip_seconds(3, with_references=False) == 4
    assert cost.billed_clip_seconds(5, with_references=False) == 6
    assert cost.billed_clip_seconds(5, with_references=True) == 8
    assert cost.billed_clip_seconds(12, with_references=False) == 8


# --- 2. A paid job is charged even when it leaves no asset ------------------------


class _Charged(_Provider):
    def __init__(self, *, lost=(), **kwargs):
        super().__init__(**kwargs)
        self.lost = set(lost)

    async def generate(self, request):
        if any(m in request.prompt for m in self.lost):
            raise mp.ProviderCharged("job lost after the provider took it", cost_usd=self.cost)
        return await super().generate(request)


def test_paid_job_settles_when_storage_fails(db, legal_clear, monkeypatch) -> None:  # noqa: F811
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(db)

    def refuse(*_args, **_kwargs):
        raise RuntimeError("object store is down")

    monkeypatch.setattr(gen, "store", refuse)
    media = mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="Pip")
    with pytest.raises(engine.StorageUnavailable):
        asyncio.run(engine.run_job(None, _registry(_Provider(cost=0.7)), pid, media, {},
                                   role="character_ref"))
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(0.7)
    summary = spend.spend_summary(None)
    assert summary["open_jobs"] == 0 and summary["settled_usd"] == pytest.approx(0.7)


def test_lost_provider_job_is_charged_and_unpaid_failure_released(  # noqa: F811
    db, legal_clear, storage, monkeypatch,  # noqa: F811
) -> None:
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(db)
    registry = _registry(_Charged(lost=["lost"], always_fail=["broken"], cost=0.6))
    for prompt, error in (("lost clip", mp.ProviderCharged), ("broken clip", mp.ProviderError)):
        media = mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt=prompt)
        with pytest.raises(error):
            asyncio.run(engine.run_job(None, registry, pid, media, {}, role="clip"))
    # Only the job the provider took is charged; the plain error is released.
    assert sp.get_production(None, pid)["cost_actual_usd"] == pytest.approx(0.6)
    assert spend.spend_summary(None)["open_jobs"] == 0


# --- 3. One job per production ----------------------------------------------------


def test_one_job_holds_a_production() -> None:
    class _App:
        class state:  # noqa: N801 - mimics app.state
            pass

    app = _App()
    routes._claim(app, "p1", "pipeline")
    with pytest.raises(routes.HTTPException) as info:
        routes._claim(app, "p1", "shoot")
    assert info.value.status_code == 409 and "pipeline" in info.value.detail
    routes._claim(app, "p2", "shoot")  # other productions are free
    routes._release_claim(app, "p1", "shoot")  # not the holder: no effect
    with pytest.raises(routes.HTTPException):
        routes._claim(app, "p1", "render")
    routes._release_claim(app, "p1", "pipeline")
    routes._claim(app, "p1", "render")


# --- 4. Interrupted jobs close ----------------------------------------------------


def test_interrupted_reservations_count_then_close(db, monkeypatch) -> None:  # noqa: F811
    monkeypatch.delenv(spend.MONTHLY_CAP_ENV, raising=False)
    pid = _locked(db, cap=10)
    spend.reserve(None, pid, 6)
    assert spend.settle_interrupted(None, production_id=pid) == 0  # still young
    assert spend.settle_interrupted(None, production_id=pid, older_than_s=0) == 1
    production = sp.get_production(None, pid)
    assert production["cost_actual_usd"] == pytest.approx(6)
    summary = spend.spend_summary(None)
    assert summary["open_jobs"] == 0 and summary["settled_usd"] == pytest.approx(6)
    spend.reserve(None, pid, 4)  # the cap counts the interrupted job once


# --- 5. Prompts wait for Legal's model --------------------------------------------


def test_phrase_only_prompt_review_holds(monkeypatch) -> None:
    async def no_model(prompt):
        return rights.RightsReview(digest="d", checked_by=rights.CHECKED_BY_PHRASES)

    monkeypatch.setattr(gen, "review_prompt", no_model)
    monkeypatch.setenv(gen.PROVIDER_ENV, "gemini")
    monkeypatch.delenv(gen.PHRASE_ONLY_ENV, raising=False)
    registry = _registry(_Provider())
    media = mp.MediaRequest(kind=mp.MediaKind.IMAGE, prompt="a boat")
    with pytest.raises(gen.GenerationBlocked, match="could not review"):
        asyncio.run(gen.generate(registry, media))
    monkeypatch.setenv(gen.PHRASE_ONLY_ENV, "1")
    assert asyncio.run(gen.generate(registry, media)).result.content
    monkeypatch.delenv(gen.PHRASE_ONLY_ENV)
    monkeypatch.setenv(gen.PROVIDER_ENV, "dry-run")
    assert gen.phrase_only_allowed()


# --- 6. Claude receives QC images as images ---------------------------------------


def test_anthropic_gets_inline_images_as_blocks() -> None:
    assert providers._anthropic_media_parts("plain text") is None
    parts = providers._anthropic_media_parts(
        "Look: [data:image/jpeg;base64,QUJD] and [data:application/pdf;base64,QUJD] done"
    )
    assert parts[0] == {"type": "text", "text": "Look: ["}
    assert parts[1]["type"] == "image"
    assert parts[1]["source"] == {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}
    assert {"type": "text", "text": "[Attached file: application/pdf]"} in parts
    assert parts[-1]["text"].endswith("done")
