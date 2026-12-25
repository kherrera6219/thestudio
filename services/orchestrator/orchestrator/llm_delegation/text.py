"""Text helpers for model calls: redaction, response extraction and JSON recovery."""

from __future__ import annotations

import json
import re
from typing import Any

_CONTROL_CHAR_PATTERN = re.compile(r"[\u0000-\u001F\u007F]")
_EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_SECRET_LIKE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_-])(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"
)


# Hard cap on the string length fed to the redaction regexes. Inputs are
# uncontrolled (LLM output, mission context) and the email pattern can backtrack
# super-linearly, so we bound the scan length before any regex runs (ReDoS guard).
_MAX_CLEAN_INPUT_CHARS = 120_000


def _clean_text(value: Any, *, max_length: int = 160) -> str:
    text = str(value)[:_MAX_CLEAN_INPUT_CHARS]
    text = _CONTROL_CHAR_PATTERN.sub(" ", text).strip()
    text = _EMAIL_PATTERN.sub("[redacted-email]", text)
    text = _SECRET_LIKE_PATTERN.sub("[redacted-secret]", text)
    return text[:max_length]


def _extract_openai_text(payload: dict[str, Any]) -> str | None:
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()
    choices = payload.get("choices")
    if isinstance(choices, list):
        for choice in choices:
            if not isinstance(choice, dict):
                continue
            message = choice.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    return content.strip()
    output = payload.get("output")
    if isinstance(output, list):
        text_chunks: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                text = block.get("text")
                if isinstance(text, str) and text.strip():
                    text_chunks.append(text.strip())
        if text_chunks:
            return "\n".join(text_chunks)
    return None


def _extract_anthropic_text(payload: dict[str, Any]) -> str | None:
    content = payload.get("content")
    if not isinstance(content, list):
        return None
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") != "text":
            continue
        text = block.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    if not parts:
        return None
    return "\n".join(parts)


def _extract_gemini_text(payload: dict[str, Any]) -> str | None:
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        return None
    lines: list[str] = []
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content")
        if not isinstance(content, dict):
            continue
        parts = content.get("parts")
        if not isinstance(parts, list):
            continue
        for part in parts:
            if not isinstance(part, dict):
                continue
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                lines.append(text.strip())
    if not lines:
        return None
    return "\n".join(lines)


def _find_balanced_json_objects(text: str) -> list[str]:
    """Return every top-level balanced ``{...}`` span in ``text``, in order,
    honoring string literals and escapes so braces inside quoted values don't
    prematurely close a span.

    A naive greedy regex (``\\{.*\\}``) spans from the very first ``{`` to the
    very last ``}`` in the whole text, so any second JSON-like block or brace
    inside prose (an example, an aside, a code snippet) merges into one
    unparseable candidate and discards an otherwise valid object.
    """
    spans: list[str] = []
    depth = 0
    in_string = False
    escaped = False
    start = -1
    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start != -1:
                spans.append(text[start : index + 1])
                start = -1
    return spans


def _extract_decision_payload(raw_text: str | None) -> dict[str, Any] | None:
    if not isinstance(raw_text, str) or not raw_text.strip():
        return None
    candidate = raw_text.strip()
    spans = _find_balanced_json_objects(candidate)
    # LLMs typically emit reasoning/preamble (which may itself contain example
    # JSON or braces) before the actual decision object, so the answer is most
    # often the LAST top-level object, not the first. Try from the end,
    # falling back through earlier spans, then the raw text itself.
    candidates = list(reversed(spans)) or [candidate]
    for text_candidate in candidates:
        try:
            parsed = json.loads(text_candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None
