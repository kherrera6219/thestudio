"""studio_text_spend.py: writing and review calls count toward the spending caps.

Each text call reserves what it could cost before it is made and settles with what the
provider reported after (tokens, thinking included), like a generation job. Calls made
while the brief is still a draft count too. A reply the studio could not use was still
paid for, so its tokens count as well. A call that was sent and never answered (a timeout,
a dropped connection, a cancellation) may be billed too, so it counts at its estimate.

Work outside any production, such as the benchmark, counts toward the monthly cap alone
and says so with ``activity.studio_work``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any, Final

from . import llm_pricing, storage_spend
from .llm_delegation.config import current_billed_usage
from .settings import load_settings
from .spend_settling import finish, hold
from .studio import activity, watching

LOGGER = logging.getLogger(__name__)

# Pictures and sound travel inside the prompt as data URLs. Models bill them by content,
# not by the length of the encoding.
_ATTACHMENT: Final[re.Pattern[str]] = re.compile(
    r"data:([\w.+-]+/[\w.+-]+(?:;[a-z]+=[\d.]+)*);base64,[A-Za-z0-9+/=]+"
)
ATTACHMENT_TOKENS: Final[int] = 5_000
# Room for the answer and the model's thinking, which is billed as output.
# The first real film: a creative plan came to about 16,000.
RESERVED_OUTPUT_TOKENS: Final[int] = 20_480
# Models that run here, or no model at all: nobody bills these calls.
LOCAL_PROVIDERS: Final[frozenset[str]] = frozenset({"ollama", "vllm", "local", "sample"})


def reservation_usd(provider: str, model: str, prompt: str) -> float:
    """What a call could cost: its text, its attachments and a long answer."""
    if provider in LOCAL_PROVIDERS:
        return 0.0
    attached = sum(watching.tokens(m) or ATTACHMENT_TOKENS for m in _ATTACHMENT.findall(prompt))
    # The estimate reads four characters as one token.
    padded = _ATTACHMENT.sub("", prompt) + " " * (attached * 4)
    return round(
        llm_pricing.estimate_call_cost_usd(
            provider=provider, model=model, prompt=padded, max_tokens=RESERVED_OUTPUT_TOKENS
        ),
        4,
    )


def billed_usd(calls: list[dict[str, Any]], reserved: float, prompt: str = "") -> float:
    """The cost of the answers that came back, plus the estimate of each lost one.

    An unpriced model costs what was reserved. A lost call is priced for the model that was
    asked, which may be the fallback.
    """
    total = 0.0
    for call in calls:
        if call["provider"] in LOCAL_PROVIDERS:
            continue
        if call.get("unanswered"):
            asked = prompt and call["provider"]
            total += reservation_usd(call["provider"], call["model"], prompt) if asked else reserved
            continue
        cost = llm_pricing.estimate_cost_with_cache_breakdown(**call)["cost_usd"]
        total += reserved if cost is None else float(cost)
    return round(total, 4)


@asynccontextmanager
async def counted(
    recommendation: Mapping[str, Any], prompt: str, *, purpose: str
) -> AsyncIterator[None]:
    """Reserve one text call, let it run, then settle with what it cost.

    Raises ``SpendRefused`` before the call when it would pass a cap.
    """
    production_id = activity.current_production.get() or None
    if production_id is None and not activity.current_studio_work.get():
        LOGGER.warning("%s runs outside a production, so its cost is not counted", purpose)
        yield
        return
    settings = load_settings()
    amount = reservation_usd(
        str(recommendation.get("provider") or "gemini").lower(),
        str(recommendation.get("model") or ""),
        prompt,
    )
    reservation = await hold(
        settings,
        lambda: storage_spend.reserve_text(settings, production_id, amount, purpose=purpose),
    )
    calls: list[dict[str, Any]] = []
    token = current_billed_usage.set(calls)
    try:
        yield
    finally:
        current_billed_usage.reset(token)
        cost = billed_usd(calls, amount, prompt)
        rid = reservation["reservation_id"]
        try:
            await finish(storage_spend.settle_text, settings, rid, cost)
        except Exception:
            # Left open, the reservation still counts, and ``settle_interrupted`` closes it.
            LOGGER.warning("could not settle text call %s", rid, exc_info=True)
