# Privacy Policy — theStudio

Document number: TS-8.01
Document version: 2.3
Last updated: 2026-12-25
Status: Draft; legal review required
Audience: Operators, maintainers, legal reviewers, and compliance reviewers

## 1. Overview

theStudio is self-hosted software that turns a person's idea into an AI-generated video.
This policy describes what data theStudio stores and where it sends it. It applies to
operators running theStudio, contributors to the codebase, and anyone integrating with its
API. theStudio has no hosted service of its own: the operator runs it and is the data
controller.

## 2. Data stored

| Data | Where | Purpose |
|---|---|---|
| Production records: title, brief (idea, audience, style, characters, narrator voice, platforms, budget), status, events | PostgreSQL | Running and auditing the production |
| Producer chat messages | PostgreSQL, with the production | Filling in the brief |
| Scripts, shot plans, reviews and review notes | PostgreSQL | The production itself |
| Spend reservations and charges | PostgreSQL | Caps and cost reporting |
| Generated media: reference images, shots, takes, voice, music, sound, renders, masters, thumbnails, provenance manifests | Object store (SeaweedFS) | The production itself |
| Text model usage (tokens, cost, duration, role) | PostgreSQL (the production's spend records) | Cost tracking and the spending caps |
| Role heartbeats | PostgreSQL, Redis | Status display |
| Provider API keys | Console vault (encrypted with AES-256-GCM) or HashiCorp Vault | Calling providers |
| Logs and traces | Docker logs, Loki, Jaeger when enabled | Operations |

theStudio's content rules forbid real people and real footage, so a brief should not hold
personal data about anyone else. Operators remain responsible for what users type.

## 3. Data sent to third parties

theStudio calls cloud AI providers chosen by the operator:

| Provider | What is sent |
|---|---|
| Google Gemini (text, Omni video, Nano Banana images, TTS, Lyria music) | Role prompts built from the brief and script; shot prompts; reference images for video and thumbnails; narration text. Media requests ask Google not to store them (`store: false`). Google still keeps prompts, context and answers for 55 days to detect misuse ([Google's policy](https://ai.google.dev/gemini-api/docs/usage-policies)); the app says so at first setup and in Settings |
| xAI Grok Imagine (optional) | Shot prompts and reference images |
| ElevenLabs (optional) | Sound-effect descriptions |
| OpenAI, Anthropic (optional) | Role prompts when chosen for a role |

Before any text prompt leaves, PII-shaped strings (emails, phone numbers, card numbers,
keys and similar) are redacted and secret patterns are scanned
([LLM_SAFETY_AND_DOCUMENT_PARSER.md](LLM_SAFETY_AND_DOCUMENT_PARSER.md)). Media prompts are
checked for rights issues but not redacted. Each provider's own terms, retention and
data-processing commitments apply; the operator must accept them.

Nothing else leaves the machine unless the operator configures it (for example a pager
webhook or an external log store).

## 4. Retention

| Data | Default | Control |
|---|---|---|
| Productions and their records | Until deleted | Database admin |
| Generated media | Until cleaned up | Media cleanup in **Settings → Housekeeping** (preview by default, never scheduled), size limits in `studio/storage_policy.py` |
| Audit tables | 90 days | `AUDIT_RETENTION_DAYS`, `make prune-audit` |
| Object Lock retention on legal-hold objects | 90 days | `OBJECT_STORAGE_RETENTION_DAYS`, `OBJECT_STORAGE_LEGAL_HOLD_ON_FAIL` |
| Redis streams | Rolling window | `MAX_STREAM_LEN` |

## 5. Security

TLS between services and data stores, role-based API keys with no built-in defaults in
production, an encrypted vault, non-root containers, an isolated render network, and
prompt-injection screening on the Producer chat. See [../SECURITY.md](../SECURITY.md).

## 6. Generated content

Every master carries a provenance manifest, an embedded `ai_generated` tag and, when
signing is set up, a C2PA Content Credential. Operators should keep these when publishing
and use each platform's AI-content label.

## 7. Operator responsibilities

- Control access to the console, the API and the data volumes.
- Encrypt the disks that hold the volumes.
- Accept each AI provider's terms and data-processing agreement.
- Set and enforce retention and deletion; handle access and erasure requests (GDPR Art.
  15 and 17, CCPA).
- Report breaches as the law requires (GDPR Art. 33, CCPA §1798.82).

## 8. Contact

Use the channels in [../SECURITY.md](../SECURITY.md).
