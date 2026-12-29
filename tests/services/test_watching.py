"""How a model gets a clip or a film to watch."""

from __future__ import annotations

import importlib
import json

import pytest

watching = importlib.import_module("orchestrator.studio.watching")
gemini_api = importlib.import_module("orchestrator.llm_delegation.gemini_api")
openai_api = importlib.import_module("orchestrator.llm_delegation.openai_api")
text_spend = importlib.import_module("orchestrator.studio_text_spend")
qc = importlib.import_module("orchestrator.studio.qc")

CLIP = {"video_b64": "QUJD", "measurements": {"duration_s": 3.0}}


def test_gemini_is_told_how_closely_to_watch() -> None:
    prompt = "\n".join(["Look.", watching.video_block("The clip", CLIP), "Answer."])
    parts = gemini_api._payload(prompt, None, grounded=False)["contents"][0]["parts"]
    (video,) = [p for p in parts if "inlineData" in p]
    assert video == {
        "inlineData": {"mimeType": "video/mp4", "data": "QUJD"},
        "videoMetadata": {"fps": 8.0},
    }
    still = gemini_api._payload(qc.image_block("a", "image/png", "QUJD"), None, grounded=False)
    assert still["contents"][0]["parts"][1] == {
        "inlineData": {"mimeType": "image/png", "data": "QUJD"}
    }


def test_a_model_without_video_is_told_that_one_was_there() -> None:
    prompt = watching.video_block("The clip", CLIP) + qc.image_block("a", "image/png", "QUJD")
    sent = json.dumps(openai_api._user_content(prompt))
    assert "[Attached file: video/mp4" in sent and sent.count("QUJD") == 1


def test_a_long_film_is_watched_at_a_lower_rate() -> None:
    assert watching.rate(3) == 8 and watching.rate(300) == 3
    assert watching.video_block("The film", {"measurements": {"duration_s": 900}}) == ""


def test_the_price_of_watching_is_reserved() -> None:
    def reserved(seconds: float) -> float:
        sampled = {"video_b64": "QUJD", "measurements": {"duration_s": seconds}}
        block = watching.video_block("The film", sampled)
        return text_spend.reservation_usd("gemini", "gemini-4-carbon", block)

    # 112 seconds: 896 pictures of 70 tokens, and the sound.
    tokens = 112 * (8 * 70 + 32)
    assert reserved(112) - reserved(1) == pytest.approx((tokens - 592) * 0.004 / 1000, abs=0.001)


def test_a_reviewer_follows_what_moves() -> None:
    raw = {"scores": dict.fromkeys(qc.SCORE_KEYS, 9), "motion": "the ball flies  to him"}
    review = qc.parse_review("s1", raw)
    assert review.motion == "the ball flies to him" and review.to_dict()["motion"]
    assert [qc.keyframe_count(s) for s in (None, 1, 3, 10)] == [8, 8, 12, 16]
