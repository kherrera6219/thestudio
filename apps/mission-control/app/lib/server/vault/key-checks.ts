/** Whether a key looks right, and whether its provider takes it. */

import { text } from "../config";
import {
  CURRENT_ANTHROPIC_MODEL,
  CURRENT_GEMINI_MODEL,
  normalizeModel,
  normalizeProvider,
  type VaultProvider,
} from "./models";

type Verdict = { valid: boolean; reason: string };

/** What a key of each provider looks like, and what to say when it does and when it does not. */
const KEY_FORMATS: Partial<Record<VaultProvider, { fits: (key: string) => boolean; yes: string; no: string }>> = {
  openai: {
    fits: (key) => key.startsWith("sk-"),
    yes: "OpenAI key format looks valid.",
    no: "OpenAI keys usually start with sk-.",
  },
  anthropic: {
    fits: (key) => key.startsWith("sk-ant-"),
    yes: "Anthropic key format looks valid.",
    no: "Anthropic keys usually start with sk-ant-.",
  },
  gemini: {
    fits: (key) => key.length >= 20,
    yes: "Gemini key format looks valid.",
    no: "Gemini key appears too short.",
  },
  xai: {
    fits: (key) => key.startsWith("xai-"),
    yes: "xAI key format looks valid.",
    no: "xAI keys usually start with xai-.",
  },
  seedance: {
    fits: (key) => key.length >= 20,
    yes: "BytePlus key format looks valid.",
    no: "BytePlus key appears too short.",
  },
  elevenlabs: {
    fits: (key) => key.startsWith("sk_") && key.length >= 20,
    yes: "ElevenLabs key format looks valid.",
    no: "ElevenLabs keys usually start with sk_.",
  },
  github: {
    fits: (key) => key.startsWith("ghp_") || key.startsWith("github_pat_"),
    yes: "GitHub token format looks valid.",
    no: "GitHub PAT usually starts with ghp_ or github_pat_.",
  },
};

export function testSecret(provider: string, secret: string): Verdict {
  const candidate = secret.trim();
  if (candidate.length < 8) {
    return { valid: false, reason: "Secret appears too short." };
  }
  if (candidate.startsWith("AIza")) {
    return { valid: true, reason: "Gemini key accepted for cross-model test mode." };
  }
  const format = KEY_FORMATS[normalizeProvider(provider)];
  if (!format) return { valid: true, reason: "Operator key stored." };
  const valid = format.fits(candidate);
  return { valid, reason: valid ? format.yes : format.no };
}

// Base URLs/headers mirror services/orchestrator/orchestrator/llm_delegation/config.py
// exactly, so a preflight pass/fail reflects what the real mission pipeline will see.
const OPENAI_BASE_URL = text("OPENAI_BASE_URL").replace(/\/+$/, "");
const ANTHROPIC_BASE_URL = text("ANTHROPIC_BASE_URL").replace(/\/+$/, "");
const ANTHROPIC_VERSION = text("ANTHROPIC_VERSION");
const GEMINI_BASE_URL = text("GEMINI_BASE_URL").replace(/\/+$/, "");
const PREFLIGHT_TIMEOUT_MS = 8_000;

type ProviderPreflightResult = {
  valid: boolean;
  reason: string;
  live_checked: boolean;
};

async function fetchWithTimeout(input: string, init: RequestInit): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), PREFLIGHT_TIMEOUT_MS);
  try {
    return await fetch(input, { ...init, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

/** Real, minimal outbound call per provider — used by the Settings "Test
 * Connection" action so operators see the actual live provider status
 * rather than just a key-format guess. */
export async function preflightProviderCall(
  provider: string,
  secret: string,
  model?: string,
): Promise<ProviderPreflightResult> {
  const normalizedProvider = normalizeProvider(provider);
  const resolvedModel = normalizeModel(model, normalizedProvider);
  const candidate = secret.trim();

  if (/e2e|mock|dummy|fake/i.test(candidate)) {
    const fmt = testSecret(provider, secret);
    return {
      valid: fmt.valid,
      reason: fmt.valid
        ? `${normalizedProvider.toUpperCase()} key format looks valid (test mode).`
        : fmt.reason,
      live_checked: false,
    };
  }


  try {

    if (normalizedProvider === "openai") {
      const response = await fetchWithTimeout(`${OPENAI_BASE_URL}/models`, {
        method: "GET",
        headers: { Authorization: `Bearer ${candidate}` },
      });
      if (response.ok) {
        return { valid: true, reason: "OpenAI accepted the key (models list call succeeded).", live_checked: true };
      }
      return {
        valid: false,
        reason: `OpenAI rejected the key (HTTP ${response.status}).`,
        live_checked: true,
      };
    }

    if (normalizedProvider === "anthropic") {
      const response = await fetchWithTimeout(`${ANTHROPIC_BASE_URL}/messages`, {
        method: "POST",
        headers: {
          "x-api-key": candidate,
          "anthropic-version": ANTHROPIC_VERSION,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model: resolvedModel || CURRENT_ANTHROPIC_MODEL,
          max_tokens: 1,
          messages: [{ role: "user", content: "ping" }],
        }),
      });
      if (response.ok) {
        return { valid: true, reason: "Anthropic accepted the key (minimal message call succeeded).", live_checked: true };
      }
      return {
        valid: false,
        reason: `Anthropic rejected the key or model (HTTP ${response.status}).`,
        live_checked: true,
      };
    }

    if (normalizedProvider === "gemini") {
      const candidateModel = resolvedModel || CURRENT_GEMINI_MODEL;
      const geminiModel = candidateModel === "gemini-4-tiered" ? "gemini-helium" : candidateModel;

      const response = await fetchWithTimeout(
        `${GEMINI_BASE_URL}/models/${geminiModel}:generateContent`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "x-goog-api-key": candidate,
          },
          body: JSON.stringify({
            contents: [{ parts: [{ text: "ping" }] }],
            generationConfig: { maxOutputTokens: 1 },
          }),
        },
      );
      if (response.ok) {
        return { valid: true, reason: "Gemini accepted the key (minimal generateContent call succeeded).", live_checked: true };
      }
      return {
        valid: false,
        reason: `Gemini rejected the key or model (HTTP ${response.status}).`,
        live_checked: true,
      };
    }

    // No live call defined for this provider (github PAT, operator key) —
    // format validity is the best available signal.
    const formatResult = testSecret(provider, secret);
    return { ...formatResult, live_checked: false };
  } catch (error) {
    const rawMessage = error instanceof Error ? error.message : "network error";
    const trimmedSecret = secret.trim();
    const redactedMessage = (
      trimmedSecret
        ? rawMessage
            .replaceAll(trimmedSecret, "[REDACTED]")
            .replaceAll(encodeURIComponent(trimmedSecret), "[REDACTED]")
        : rawMessage
    ).replace(/([?&]key=)[^&\s]+/gi, "$1[REDACTED]");
    return {
      valid: false,
      reason: `Unable to reach ${normalizedProvider} to verify the key: ${redactedMessage}.`,
      live_checked: false,
    };
  }
}
