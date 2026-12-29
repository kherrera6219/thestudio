"""One call to Google's Gemini API, with search when the step asked for it."""

from __future__ import annotations

import logging
from typing import Any

from ..studio.watching import split_rate
from . import config
from .config import GEMINI_BASE_URL, GEMINI_TIMEOUT_SECONDS, note_billed_usage
from .text import _extract_decision_payload, _extract_gemini_text
from .transport import (
    _LAST_REPLY_TRUNCATED,
    post_for_json,
    provider_key,
    section,
    split_inline_media,
)

LOGGER = logging.getLogger(__name__)

_MAX_GROUNDING_SOURCES = 10
_CUT_OFF = frozenset({"MAX_TOKENS", "CONTINUATION"})


def _model_id(model: str) -> str:
    if str(model or "").strip().lower() in {"", "auto", "tiered", "gemini-4-tiered"}:
        return "gemini-4-neon"
    if model == "gemini-4-helium":
        return "gemini-helium"  # the id settings saved before 2026-12-25
    return model


def _note_gemini_usage(model: str, body: dict[str, Any]) -> None:
    usage = section(body, "usageMetadata")
    note_billed_usage(
        "gemini",
        model,
        usage.get("promptTokenCount"),
        # Gemini reports thinking apart from the answer and bills both as output.
        int(usage.get("candidatesTokenCount") or 0) + int(usage.get("thoughtsTokenCount") or 0),
        cached_input_tokens=usage.get("cachedContentTokenCount"),
    )


def _media_part(mime: str, data: str) -> dict[str, Any]:
    plain, fps = split_rate(mime)
    part: dict[str, Any] = {"inlineData": {"mimeType": plain, "data": data}}
    if fps:
        part["videoMetadata"] = {"fps": fps}
    return part


def _payload(prompt: str, system_prompt: str | None, *, grounded: bool) -> dict[str, Any]:
    parts: list[dict[str, Any]] = [
        _media_part(mime, data) if mime else {"text": data}
        for mime, data in split_inline_media(prompt)
    ]
    level = config.current_thinking_level.get() or config._GEMINI_THINKING_LEVEL
    payload: dict[str, Any] = {
        "contents": [{"parts": parts or [{"text": prompt}]}],
        "generationConfig": {
            "thinkingConfig": {"thinkingLevel": level},
        },
    }
    if system_prompt:
        payload["system_instruction"] = {"parts": [{"text": system_prompt}]}
    if grounded:
        # Google runs the search itself and names its sources in groundingMetadata.
        payload["tools"] = [{"google_search": {}}]
    return payload


def _finish_reason(body: dict[str, Any]) -> str | None:
    candidates = body.get("candidates")
    first = candidates[0] if isinstance(candidates, list) and candidates else None
    return first.get("finishReason") if isinstance(first, dict) else None


async def _call_gemini(
    model: str,
    prompt: str,
    *,
    call_context: str,
    system_prompt: str | None = None,
) -> dict[str, Any] | None:
    api_key = provider_key("gemini")
    if not api_key:
        return None
    model = _model_id(model)
    grounded = config.current_grounding_enabled.get() and config.GEMINI_GROUNDING_ENABLED
    body = await post_for_json(
        f"{GEMINI_BASE_URL}/models/{model}:generateContent",
        json_payload=_payload(prompt, system_prompt, grounded=grounded),
        # A header, because the ?key= form would put the key in request logs.
        headers={"content-type": "application/json", "x-goog-api-key": api_key},
        timeout=GEMINI_TIMEOUT_SECONDS,
        call_context=f"{call_context} gemini",
    )
    if body is None:
        return None
    _note_gemini_usage(model, body)
    text = _extract_gemini_text(body)
    parsed = _extract_decision_payload(text)
    if parsed is None:
        finish = _finish_reason(body)
        if finish in _CUT_OFF:
            _LAST_REPLY_TRUNCATED.set(True)
        # The step falls back to a plain result, so this line is the only trace of why.
        usage = section(body, "usageMetadata")
        LOGGER.warning(
            "%s gemini reply was not a JSON object (chars=%d finish=%s grounded=%s "
            "output_tokens=%s thinking_tokens=%s)",
            call_context,
            len(text or ""),
            finish,
            grounded,
            usage.get("candidatesTokenCount"),
            usage.get("thoughtsTokenCount"),
        )
        if finish in _CUT_OFF and not text and config.current_thinking_level.get() != "low":
            # It thought until no room was left for the answer; asking the same way would too.
            _LAST_REPLY_TRUNCATED.set(False)
            with config.thinking("low"):
                return await _call_gemini(
                    model, prompt, call_context=call_context, system_prompt=system_prompt
                )
    elif grounded:
        parsed["__grounding_sources__"] = _extract_gemini_grounding_sources(body)
    return parsed


def _extract_gemini_grounding_sources(body: dict[str, Any]) -> list[dict[str, str]]:
    """Return the sources a grounded answer was built from.

    Kept with the result, so a looked-up fact can be told from an invented one.
    """
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    for candidate in body.get("candidates") or []:
        if not isinstance(candidate, dict):
            continue
        grounding = candidate.get("groundingMetadata")
        if not isinstance(grounding, dict):
            continue
        for chunk in grounding.get("groundingChunks") or []:
            web = chunk.get("web") if isinstance(chunk, dict) else None
            if not isinstance(web, dict):
                continue
            uri = str(web.get("uri") or "").strip()
            title = str(web.get("title") or "").strip()
            if not uri or uri in seen:
                continue
            seen.add(uri)
            sources.append({"uri": uri[:500], "title": title[:200]})
            if len(sources) >= _MAX_GROUNDING_SOURCES:
                return sources
    return sources
