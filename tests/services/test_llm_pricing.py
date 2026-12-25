import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

pricing = importlib.import_module("orchestrator.llm_pricing")


def test_estimate_cost_known_model() -> None:
    cost, known = pricing._estimate_cost("openai", "gpt-5.5", 1000, 1000)
    # (1000*0.005 + 1000*0.015) / 1000 = 0.02
    assert known is True
    assert cost == 0.02


def test_estimate_cost_prefix_match() -> None:
    # "gpt-5.5-turbo" is not an exact key but starts with "gpt-5.5"
    cost, known = pricing._estimate_cost("openai", "gpt-5.5-turbo", 1000, 0)
    assert known is True
    assert cost == 0.005


def test_estimate_cost_unknown_provider() -> None:
    cost, known = pricing._estimate_cost("nonsense", "model-x", 1000, 1000)
    assert known is False
    assert cost is None


def test_estimate_cost_unknown_model() -> None:
    cost, known = pricing._estimate_cost("openai", "totally-unknown-9000", 100, 100)
    assert known is False
    assert cost is None


def test_estimate_cost_gemini_known() -> None:
    cost, known = pricing._estimate_cost("gemini", "gemini-3.5-flash", 1000, 1000)
    # (1000*0.00150 + 1000*0.009) / 1000 = 0.0105
    assert known is True
    assert round(cost, 6) == 0.0105


def test_estimate_cost_gemini_3_7_flash() -> None:
    cost, known = pricing._estimate_cost("gemini", "gemini-3.7-flash", 1000, 1000)
    # (1000*0.00075 + 1000*0.00375) / 1000 = 0.0045
    assert known is True
    assert round(cost, 6) == 0.0045


def test_cached_tokens_are_cheaper_and_counted_the_way_each_provider_reports_them() -> None:
    # Gemini counts cached tokens inside the input, Anthropic apart from it.
    gemini = pricing.estimate_cost_with_cache_breakdown(
        "gemini", "gemini-4-neon", 1000, 0, cached_input_tokens=1000
    )
    anthropic = pricing.estimate_cost_with_cache_breakdown(
        "anthropic", "claude-opus-5-5", 0, 0, cached_input_tokens=1000
    )
    assert gemini["cost_usd"] == 0.00015
    assert anthropic["cost_usd"] == 0.001
