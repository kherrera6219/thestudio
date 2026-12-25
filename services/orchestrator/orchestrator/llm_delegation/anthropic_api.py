"""One call to Anthropic's Messages API."""

from __future__ import annotations

from typing import Any

from .capabilities import get_model_capabilities
from .config import (
    ANTHROPIC_BASE_URL,
    ANTHROPIC_TIMEOUT_SECONDS,
    ANTHROPIC_VERSION,
    note_billed_usage,
)
from .text import _extract_anthropic_text, _extract_decision_payload
from .transport import (
    _LAST_REPLY_TRUNCATED,
    post_for_json,
    provider_key,
    section,
    split_inline_media,
)

_ANTHROPIC_IMAGE_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})
# Writing to the prompt cache costs extra, which only pays off for long prompts.
_CACHE_FROM_CHARS = 1024
_CACHED: dict[str, Any] = {"cache_control": {"type": "ephemeral"}}


def _anthropic_media_parts(prompt: str) -> list[dict[str, Any]] | None:
    """Split a prompt with inline ``data:`` images into Messages API content blocks.

    Returns None when the prompt has no inline image, so plain prompts keep
    their caching. Media types Claude cannot read become a short text note.
    """
    parts: list[dict[str, Any]] = []
    has_image = False
    for mime, data in split_inline_media(prompt):
        if not mime:
            parts.append({"type": "text", "text": data})
        elif mime in _ANTHROPIC_IMAGE_TYPES:
            source = {"type": "base64", "media_type": mime, "data": data}
            parts.append({"type": "image", "source": source})
            has_image = True
        else:
            parts.append({"type": "text", "text": f"[Attached file: {mime}]"})
    return parts if has_image else None


def _user_content(prompt: str) -> list[dict[str, Any]] | str:
    media = _anthropic_media_parts(prompt)
    if media is not None:
        return media
    if len(prompt) > _CACHE_FROM_CHARS:
        return [{"type": "text", "text": prompt, **_CACHED}]
    return prompt


def _note_anthropic_usage(model: str, body: dict[str, Any]) -> None:
    usage = section(body, "usage")
    note_billed_usage(
        "anthropic",
        model,
        usage.get("input_tokens"),
        usage.get("output_tokens"),
        cached_input_tokens=usage.get("cache_read_input_tokens"),
        cache_write_tokens=usage.get("cache_creation_input_tokens"),
    )


async def _call_anthropic(
    model: str,
    prompt: str,
    *,
    call_context: str,
    system_prompt: str | None = None,
) -> dict[str, Any] | None:
    api_key = provider_key("anthropic")
    if not api_key:
        return None
    payload: dict[str, Any] = {
        "model": model,
        # The API needs a limit. Scripts and shot lists are long, and a reply cut short is
        # lost whole, so ask for all the model can write.
        "max_tokens": get_model_capabilities("anthropic", model).max_output_tokens,
        "messages": [{"role": "user", "content": _user_content(prompt)}],
    }
    if system_prompt:
        payload["system"] = [{"type": "text", "text": system_prompt, **_CACHED}]
    body = await post_for_json(
        f"{ANTHROPIC_BASE_URL}/messages",
        json_payload=payload,
        headers={
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "anthropic-beta": "prompt-caching-2024-07-31",
            "content-type": "application/json",
        },
        timeout=ANTHROPIC_TIMEOUT_SECONDS,
        call_context=f"{call_context} anthropic",
    )
    if body is None:
        return None
    _note_anthropic_usage(model, body)
    if body.get("stop_reason") == "max_tokens":
        _LAST_REPLY_TRUNCATED.set(True)
    return _extract_decision_payload(_extract_anthropic_text(body))
