# LLM Safety Checks

Document number: TS-4.05
Document version: 2.1
Last updated: 2026-12-28
Status: Canonical
Audience: Developers, Security

The safety checks on text model calls. The document parser this file used to describe
(PDF, Word and PowerPoint attachments for theFactory's missions) was removed with the
software pipeline; theStudio takes no file attachments.

Content rights (no real people, no copyrighted characters, brands or lyrics) are a
separate, model-based check in `studio/rights.py`; see
[ARCHITECTURE.md](ARCHITECTURE.md).

## Where the checks run

| Check | Module | When |
|---|---|---|
| PII redaction | `shared_runtime/pii_guard.py` (`redact_pii`) | Every text call, in `llm_delegation._call_with_recommendation` |
| Outbound secret scan | `orchestrator/llm_safety.py` (`check_outbound_prompt`, `sanitize_outbound_prompt`) | Every text call, right after redaction |
| Prompt-injection scan | `shared_runtime/prompt_guard.py`, through `llm_delegation.check_user_input` | The user's message in the Producer chat, before it goes into a prompt |

Media prompts sent to Gemini, xAI, BytePlus or ElevenLabs don't pass through these checks; they go
through the rights check and the provider's own safety filters (a refused prompt is
rewritten, not retried as is).

## `pii_guard.py`

`redact_pii(text)` returns the redacted text and the matches. It replaces SSNs, card
numbers, emails, US and international phone numbers, JWTs, long hex or base64 strings that
look like keys, `password=…`-style pairs and IPv4 addresses with `[REDACTED-…]` markers.

## `llm_safety.py`

- `check_outbound_prompt(prompt, call_context)` returns violations for OpenAI-style
  `sk-…` keys, GitHub tokens (`ghp_`, `github_pat_`), SSNs and Visa or Mastercard numbers.
- With `LLM_SAFETY_BLOCK_ENABLED=true` a violation blocks the call (the caller gets no
  result and falls back). With the default `false`, `sanitize_outbound_prompt` replaces the
  matches with `[REDACTED]` and the call goes ahead.
- `check_inbound_response` (jailbreak markers in model output) exists but nothing calls
  it.

## `prompt_guard.py`

Scores text for prompt-injection patterns and returns a risk level. `check_user_input`
blocks when the risk reaches `PROMPT_GUARD_BLOCK_LEVEL` (default `high`) and
`PROMPT_GUARD_BLOCK_ENABLED` is `true` (the default). A blocked Producer message gets the
deterministic fallback reply instead of a model reply.

## Limits

All three are regular expressions and heuristics. They catch the common shapes; an
obfuscated secret or a crafted injection can get past them. They are a layer of defence,
not a guarantee.

## Related

- [LLM_DELEGATION.md](LLM_DELEGATION.md): the call path these checks sit in
- [SETTINGS_REFERENCE.md](SETTINGS_REFERENCE.md): `LLM_SAFETY_BLOCK_ENABLED`, `PROMPT_GUARD_BLOCK_ENABLED`, `PROMPT_GUARD_BLOCK_LEVEL`
- [DATA_CLASSIFICATION_POLICY.md](DATA_CLASSIFICATION_POLICY.md)
