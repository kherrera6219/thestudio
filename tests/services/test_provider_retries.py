"""When a provider's failed call is tried again, how long that waits, and when it stops."""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "orchestrator"))

from orchestrator import http_outcomes, llm_delegation, studio_takes
from orchestrator.llm_delegation import transport
from orchestrator.studio import media_providers as mp
from orchestrator.studio.providers import ordering

NOW = datetime(2026, 12, 26, 12, 0, 0, tzinfo=UTC)


def _answer(status: int, retry_after: str | None = None, **kwargs) -> httpx.Response:
    headers = {"Retry-After": retry_after} if retry_after is not None else None
    request = httpx.Request("POST", "https://example.test/llm")
    return httpx.Response(status, request=request, headers=headers, **kwargs)


@pytest.mark.parametrize(
    ("header", "wait"),
    [
        ("7", 7.0),
        ("1.5", 1.5),
        ("-3", 0.0),
        ("Sat, 26 Dec 2026 12:01:30 GMT", 90.0),
        ("Sat, 26 Dec 2026 11:00:00 GMT", 0.0),
        ("Sat, 26 Dec 2026 12:00:10 -0000", 10.0),
        ("soon", None),
        ("nan", None),
        ("inf", None),
        ("", None),
        (None, None),
    ],
)
def test_reading_retry_after(header, wait) -> None:
    assert http_outcomes.asked_wait_seconds(_answer(429, header), now=NOW) == wait


def test_google_names_the_wait_in_the_body() -> None:
    body = {"error": {"details": [{"@type": "Help"}, {"@type": "RetryInfo", "retryDelay": "34s"}]}}
    assert http_outcomes.asked_wait_seconds(_answer(429, json=body)) == 34.0
    assert http_outcomes.asked_wait_seconds(_answer(400, json=body)) is None
    assert http_outcomes.asked_wait_seconds(_answer(429, json=["busy"])) is None
    assert http_outcomes.asked_wait_seconds(_answer(429, text="busy")) is None


class _Provider:
    """Gives its answers in order. Sending takes ``takes`` seconds of the fake clock."""

    def __init__(self, monkeypatch, *answers, takes: float = 0.0, budget: float = 120.0) -> None:
        self.answers = list(answers)
        self.now = 0.0
        self.sent_at: list[float] = []
        self.jitter: list[float] = []

        async def post(*_args, **_kwargs) -> httpx.Response:
            self.sent_at.append(self.now)
            self.now += takes
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        async def sleep(seconds: float) -> None:
            self.now += seconds

        async def report(**_kwargs) -> None:
            return None

        def uniform(low: float, high: float) -> float:
            assert low == 0.0
            self.jitter.append(high)
            return high / 2

        monkeypatch.setattr(transport, "_post_once", post)
        monkeypatch.setattr(transport, "_send_rho_traffic_control", report)
        monkeypatch.setattr(transport, "_monotonic", lambda: self.now)
        monkeypatch.setattr(transport.random, "uniform", uniform)
        monkeypatch.setattr(llm_delegation.asyncio, "sleep", sleep)
        monkeypatch.setattr(llm_delegation, "_LLM_MAX_RETRIES", 4)
        monkeypatch.setattr(llm_delegation, "_LLM_RETRY_BASE_SECONDS", 1.0)
        monkeypatch.setattr(llm_delegation, "_LLM_RETRY_BUDGET_SECONDS", budget)

    def ask(self) -> httpx.Response | None:
        return asyncio.run(
            transport._post_with_retry(
                "https://example.test/llm",
                json_payload={},
                headers={},
                timeout=5.0,
                call_context="unit-test",
            )
        )


def test_the_pauses_are_random_and_their_limit_doubles(monkeypatch) -> None:
    provider = _Provider(
        monkeypatch, _answer(500), httpx.ConnectError(""), _answer(503), _answer(200)
    )
    assert provider.ask().status_code == 200
    assert provider.jitter == [1.0, 2.0, 4.0]
    assert provider.sent_at == [0.0, 0.5, 1.5, 3.5]


def test_never_before_the_time_the_provider_names(monkeypatch) -> None:
    provider = _Provider(monkeypatch, _answer(429, "20"), _answer(200))
    assert provider.ask().status_code == 200
    assert provider.sent_at == [0.0, 20.5]


def test_a_wait_longer_than_the_time_left_stops_at_once(monkeypatch, caplog) -> None:
    provider = _Provider(monkeypatch, _answer(503), _answer(429, "300"))
    assert provider.ask().status_code == 429
    assert provider.now == 0.5  # the second refusal was not waited out
    assert "the provider asks to wait 300 s, longer than the 120 s left" in caplog.text


def test_no_attempt_starts_after_the_budget(monkeypatch, caplog) -> None:
    provider = _Provider(monkeypatch, _answer(500), _answer(500), _answer(200), takes=70.0)
    assert provider.ask().status_code == 500
    assert provider.sent_at == [0.0, 70.5]
    assert "the 120 s for retries are used up" in caplog.text


def test_a_media_error_carries_the_wait() -> None:
    busy = ordering.error_for(_answer(429, "12"), "busy")
    assert isinstance(busy, mp.ProviderNotCharged) and busy.retry_after_s == 12.0
    broken = ordering.error_for(_answer(503, "3"), "broken")
    assert type(broken) is mp.ProviderError and broken.retry_after_s == 3.0
    assert mp.ProviderCharged("lost", cost_usd=1.0).retry_after_s is None


class _Takes(studio_takes.TakeRunner):
    """A runner whose takes always fail, asking for ``asked`` seconds; it records the pauses."""

    def __init__(self, asked: float | None, *, attempts: int = 2) -> None:
        self._max_attempts = attempts
        self._stop = asyncio.Event()
        self._refused = set()
        self._report = SimpleNamespace(failures=[])
        self.asked = asked
        self.takes = 0

    async def _one_take(self, shot, provider, attempt, *, alternate):
        self.takes += 1
        shot.retry_after_s = self.asked
        return None

    async def film_one(self) -> str:
        shot = studio_takes._Shot(shot_id="s1", route=None, media=None, references=[])
        return await self._attempts(shot, "gemini")


@pytest.fixture
def pauses(monkeypatch) -> list[float]:
    waited: list[float] = []

    async def stopped_within(_stop, seconds: float) -> bool:
        waited.append(seconds)
        return False

    monkeypatch.setattr(studio_takes, "RETRY_PAUSE_S", 4.0)
    monkeypatch.setattr(studio_takes.random, "uniform", lambda _low, high: high / 2)
    monkeypatch.setattr(studio_takes, "stopped_within", stopped_within)
    return waited


def test_a_shot_waits_before_it_is_filmed_again(pauses) -> None:
    for asked, expected in ((None, 2.0), (30.0, 32.0)):
        runner = _Takes(asked)
        assert asyncio.run(runner.film_one()) == "failed"
        assert runner.takes == 2 and pauses.pop() == expected and not pauses  # none at the end


def test_a_shot_does_not_wait_longer_than_the_maximum(pauses) -> None:
    runner = _Takes(900.0)
    assert asyncio.run(runner.film_one()) == "failed"
    assert runner.takes == 1 and not pauses
    assert "asks to wait 900 s" in runner._report.failures[0]["error"]


def test_stopping_the_shoot_ends_the_pause() -> None:
    async def run():
        runner = _Takes(100.0)
        filming = asyncio.create_task(runner.film_one())
        while not runner.takes:  # noqa: ASYNC110 - one turn of the loop, not a wait
            await asyncio.sleep(0)
        runner._stop.set()
        return await asyncio.wait_for(filming, 5), runner.takes

    assert asyncio.run(run()) == ("failed", 1)
