"""Sample mode's "model": scripted answers, read from no network."""

from __future__ import annotations

from typing import Any

from ..studio import sample_script
from .config import current_agent_id


async def _call_sample(
    model: str, prompt: str, *, call_context: str, system_prompt: str | None = None
) -> dict[str, Any]:
    """The scripted answer of the role that asks; raises when the role has none."""
    del model, system_prompt
    return sample_script.answer(current_agent_id.get() or "", call_context, prompt)
