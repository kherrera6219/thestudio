"""One call to a local model, through Ollama or a server that speaks OpenAI's format."""

from __future__ import annotations

from typing import Any

from .config import OLLAMA_BASE_URL, OLLAMA_TIMEOUT_SECONDS, note_billed_usage
from .text import _extract_decision_payload, _extract_openai_text
from .transport import post_for_json, section


async def _call_ollama(
    model: str,
    prompt: str,
    *,
    call_context: str,
    system_prompt: str | None = None,
) -> dict[str, Any] | None:
    messages: list[dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    async def post(path: str, label: str) -> dict[str, Any] | None:
        return await post_for_json(
            f"{OLLAMA_BASE_URL}{path}",
            json_payload={"model": model, "messages": messages, "stream": False},
            headers={"Content-Type": "application/json"},
            timeout=OLLAMA_TIMEOUT_SECONDS,
            call_context=f"{call_context} {label}",
        )

    body = await post("/api/chat", "ollama")
    if body is not None:
        text = section(body, "message").get("content")
        note_billed_usage("ollama", model, body.get("prompt_eval_count"), body.get("eval_count"))
    else:
        # vLLM and others only have the OpenAI-style route.
        body = await post("/v1/chat/completions", "ollama-v1")
        if body is None:
            return None
        text = _extract_openai_text(body)
        usage = section(body, "usage")
        note_billed_usage(
            "ollama", model, usage.get("prompt_tokens"), usage.get("completion_tokens")
        )
    parsed = _extract_decision_payload(text)
    return parsed if parsed is not None else {"raw_response": text or ""}
