"""One call to OpenAI's Responses API."""

from __future__ import annotations

from typing import Any

from .config import OPENAI_BASE_URL, OPENAI_TIMEOUT_SECONDS, note_billed_usage
from .text import _extract_decision_payload, _extract_openai_text
from .transport import post_for_json, provider_key, section, split_inline_media


def _user_content(prompt: str) -> list[dict[str, Any]] | str:
    """The prompt, with its inline images as image parts; a plain prompt stays as it is."""
    parts: list[dict[str, Any]] = []
    has_image = False
    for mime, data in split_inline_media(prompt):
        if not mime:
            parts.append({"type": "text", "text": data})
        elif mime.startswith("image/"):
            parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
            has_image = True
        else:
            parts.append({"type": "text", "text": f"\n[Attached file: {mime}]\n"})
    return parts if has_image else prompt


def _note_openai_usage(model: str, body: dict[str, Any]) -> None:
    usage = section(body, "usage")
    details = usage.get("input_tokens_details") or usage.get("prompt_tokens_details") or {}
    note_billed_usage(
        "openai",
        model,
        usage.get("input_tokens") or usage.get("prompt_tokens"),
        usage.get("output_tokens") or usage.get("completion_tokens"),
        cached_input_tokens=details.get("cached_tokens") if isinstance(details, dict) else 0,
    )


async def _call_openai(
    model: str,
    prompt: str,
    *,
    call_context: str,
    system_prompt: str | None = None,
) -> dict[str, Any] | None:
    api_key = provider_key("openai")
    if not api_key:
        return None
    messages: list[dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": _user_content(prompt)})
    body = await post_for_json(
        f"{OPENAI_BASE_URL}/responses",
        json_payload={"model": model, "input": messages, "reasoning": {"effort": "high"}},
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=OPENAI_TIMEOUT_SECONDS,
        call_context=f"{call_context} openai",
    )
    if body is None:
        return None
    _note_openai_usage(model, body)
    return _extract_decision_payload(_extract_openai_text(body))
