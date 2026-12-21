# Model Promotion Governance

Document number: TS-6.11
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Maintainers, AI operators, and release reviewers

## Purpose

Stop a release from shipping default models that are preview, experimental or rolling
versions without an explicit, recorded waiver.

## Text models (gated)

- Release promotion needs a machine-readable inventory of every role's default text
  model: `python scripts/export_agent_model_inventory.py`.
- `deploy/promotion-policy.json` blocks lifecycle stages `preview`, `experimental` and
  `rolling`. `allowlist_models` is empty, so no waivers are active.
- All 38 roles default to **Gemini 4 role-tiered routing** (`gemini-4-tiered`):
  `gemini-4-carbon` for the 8 flagship roles, `gemini-4-neon` for the 17 advanced roles,
  `gemini-4-hydrogen` for the 13 economy roles (`studio/roster.py`).
- The console's model picker (`apps/mission-control/app/(shell)/settings/model-options.ts`)
  offers three tiered presets (`gemini-4-tiered`, `openai-tiered`, `claude-tiered`) and
  single models from Gemini 4, OpenAI GPT-6 and Anthropic Claude 5. A per-role override is
  stored in that role's vault slot.

## Media models (not gated yet)

Media models are set by environment variables and are **not** in the inventory the gate
reads. Two of today's defaults are preview models:

| Kind | Default | Variable |
|---|---|---|
| Video (Gemini) | `veo-3.1-fast-generate-preview` (preview) | `STUDIO_GEMINI_VIDEO_MODEL` |
| Image | `imagen-4.0-generate-001` | `STUDIO_GEMINI_IMAGE_MODEL` |
| Voice | `gemini-2.5-flash-preview-tts` (preview) | `STUDIO_GEMINI_VOICE_MODEL` |
| Music | `lyria-3.5` | `STUDIO_GEMINI_MUSIC_MODEL` |
| Video (xAI) | `grok-imagine-video-1.5` | `STUDIO_XAI_VIDEO_MODEL` |
| Sound effects | `eleven_text_to_sound_v3` | `STUDIO_ELEVENLABS_SFX_MODEL` |

Until the inventory covers them, check these by hand before a release (step 4 below).
Adding them to `export_agent_model_inventory.py` is on the [TODO list](CURRENT_TODO.md).

## Gate inputs

- Model inventory: `scripts/export_agent_model_inventory.py`
- Qualification summary: `scripts/qualification_gate_summary.py`
- Policy evaluator: `scripts/promotion_gate.py`

## Commands

```bash
python scripts/export_agent_model_inventory.py
make qualification-summary
make promotion-gate
```

## Promotion checklist

1. Every default primary and fallback text model is production-approved, or allowlisted
   with a current provider-doc reference.
2. Weekly qualification evidence is current and passing.
3. Release attestation verification passes in CI.
4. Every media default above is checked against the provider's current model list and
   terms; any preview model is either replaced or accepted in the release notes.
5. Only then promote `main` or a release tag.
