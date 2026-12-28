# LLM Delegation Layer

Document number: TS-4.04
Document version: 2.5
Last updated: 2026-12-28
Status: Canonical
Audience: Developers, Architects

How theStudio's roles call **text** models (Gemini, OpenAI, Anthropic, and optionally a
local Ollama or vLLM). Media generation (video, image, voice, music, sound) does not go
through this layer; it uses the adapters in `studio/providers/` described in
[ARCHITECTURE.md](ARCHITECTURE.md).

## Who calls it

Every studio text call goes through one helper, `studio_intake._call_json(agent_id,
prompt, call_context)`, used by:

| Caller | Role examples |
|---|---|
| `studio_intake.py` | Producer chat, brief rights review |
| `studio_writing.py` | Screenwriter drafts, episode and act outlines, Script Editor review |
| `studio_generation.py` | Prompt rights checks, refusal rewrites |
| `studio_shot_review.py`, `studio_dailies.py` | Creative QC verdicts, comparing notes on the draft |
| `studio_direction.py` | Director, Production Designer, Audience Analyst, Researcher, fact check |
| `studio_art.py`, `studio_final.py` | Art Reviewer; Mix Reviewer and Director on the finished cut |
| `studio_changes.py` | The Director reads the screening notes |
| `studio_own_pictures.py` | Legal looks at a person's picture |
| `studio_translate.py` | Subtitles and the lines of a dub |
| `studio_publishing.py` | Audience Analyst with web search, and Legal, on titles and hashtags |

`_call_json` asks `llm_delegation._agent_recommendation(agent_id)` for the role's provider
and model, then calls `_call_with_agent_system`. If the call fails or returns nothing it
returns `None` and the caller uses its deterministic fallback, or, for rights and QC,
fails closed unless `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS` or `STUDIO_ALLOW_UNREVIEWED_QC` is
set (dry runs are exempt).

## Package layout (`services/orchestrator/orchestrator/llm_delegation/`)

| Module | Responsibility |
|---|---|
| `__init__.py` | Re-exports the public functions |
| `agents.py` | Role lookup, persona system prompt, and the provider/model recommendation from `agent_integrations.build_agent_integration_record` |
| `providers.py` | `_call_provider`, `_call_with_recommendation`, `_call_with_agent_system`, `check_user_input` |
| `gemini_api.py`, `openai_api.py`, `anthropic_api.py`, `ollama_api.py` | One provider's request and reply each |
| `transport.py` | Retries (`_post_with_retry`), JSON replies, inline pictures, and whether a reply was cut off or the quota ran out |
| `config.py` | Environment settings, `ContextVar`s (current settings, role, vault secrets), and `note_billed_usage`, which reports every answered call to the metrics and the studio's spending caps |
| `health.py` | Per-provider circuit breaker, health summary, startup provider preflight |
| `capabilities.py` | Per-model limits: context window, output tokens, thinking and caching support |
| `metrics.py` | `factory_llm_*` Prometheus metrics |
| `text.py` | Redaction helpers and response and JSON extraction |

## Model routing

With `GEMINI_MODEL=gemini-4-tiered` (the default) each role's tier picks its model:
flagship roles use `gemini-4-carbon`, advanced roles `gemini-4-neon`, economy roles
`gemini-helium`. A per-role override can be set in the console vault (provider and
model per `STUDIO-NN-…` slot). `LLM_PROVIDER` pins one provider; when pinned, a failed call
does not cascade to another provider.

Provider keys come from the console vault for the call when present
(`current_vault_secrets`), otherwise from the environment (`GEMINI_API_KEY`,
`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`).

## What happens on every call

`_call_with_recommendation` is the single chokepoint:

1. **PII redaction.** `shared_runtime.pii_guard.redact_pii` scrubs emails, phone numbers
   and similar from the prompt.
2. **Outbound safety check.** `llm_safety.check_outbound_prompt` flags secrets and unsafe
   content; with `LLM_SAFETY_BLOCK_ENABLED=true` the call is blocked, otherwise the prompt
   is sanitized and sent. See [LLM_SAFETY_AND_DOCUMENT_PARSER.md](LLM_SAFETY_AND_DOCUMENT_PARSER.md).
3. **Circuit breaker.** If the primary provider's circuit is open, go straight to the
   fallback provider.
4. **Call and retry.** `_post_with_retry` retries 429, 5xx and connection errors up to
   `LLM_MAX_RETRIES` (3) times. The pauses are random, up to a limit that starts at
   `LLM_RETRY_BASE_SECONDS` and doubles. A wait the provider names (`Retry-After` as seconds
   or a date, or Google's `RetryInfo`) is always kept; if it is longer than what is left of
   `LLM_RETRY_BUDGET_SECONDS` (120), the call stops at once and the log says how long the
   provider asked for. Read timeouts are not
   retried. On 429 it also sends a Protocol Rho traffic-control message that
   the orchestrator logs. A reply cut off at the output limit is not a provider failure and
   does not count toward opening the circuit.
5. **Fallback provider.** If the primary fails, try the recommendation's fallback provider
   and model, unless a provider is pinned or its circuit is open.
6. **Record usage.** Tokens, cached tokens, thinking tokens, duration and estimated cost go
   to the `factory_llm_*` metrics and, inside a production, to its spend records
   (`studio_text_spend.py`). An attempt that was sent and never answered (read timeout, dropped
   connection, cancellation) is reported with `note_unanswered_call` and counts at its
   estimate; failed connections and 4xx or 5xx answers are free. The `llm_usage_events` table is left in the database, unused.

Separately, the Producer chat screens the user's own message with
`check_user_input` (OWASP LLM01 prompt-injection detection from
`shared_runtime/prompt_guard.py`) before it is put into a prompt. Blocking is controlled by
`PROMPT_GUARD_BLOCK_ENABLED` (default `true`) and `PROMPT_GUARD_BLOCK_LEVEL` (default
`high`).

## Timeouts

`GEMINI_TIMEOUT_SECONDS` defaults to 300 s, because a plan or a picture review can take close
to three minutes. `OPENAI_TIMEOUT_SECONDS` and `ANTHROPIC_TIMEOUT_SECONDS` default to 180 s,
`OLLAMA_TIMEOUT_SECONDS` to 60 s.

## Circuit breaker and health

`health.py` opens a provider's circuit after 5 consecutive failures
(`CIRCUIT_OPEN_THRESHOLD`) for 60 s (`CIRCUIT_OPEN_SECONDS`), then lets one probe through.
Quota-exhausted responses are tracked separately. `get_provider_health_summary()` covers
a rolling 300 s window and backs `/internal/broker/provider-health`; `run_provider_preflight()`
runs at startup and its result is shown in the orchestrator's `/health`.

## Adding a text provider

1. Add `_call_<provider>()` in its own `<provider>_api.py` in the shape of the existing ones.
2. Add a response extractor in `text.py` if the response shape is new.
3. Wire it into `_call_provider()`; the circuit breaker keys on the provider name.
4. Add its key and model settings in `config.py` and `settings.py`, its capabilities in
   `capabilities.py`, and its pricing in `llm_pricing.py`.
