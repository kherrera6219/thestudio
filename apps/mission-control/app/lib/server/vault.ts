import "server-only";

import { text } from "./config";
import {
  hashicorpReady,
  vaultDeleteVaultSlot,
  vaultGetVaultSecret,
  vaultListVaultSlots,
  vaultUpdateVaultSlotMetadata,
  vaultUpsertVaultSlot,
} from "./vault/hashicorp";
import {
  localDeleteVaultSlot,
  localGetVaultSecret,
  localListVaultSlots,
  localProblem,
  localUpdateVaultSlotMetadata,
  localUpsertVaultSlot,
  localVaultReady,
} from "./vault/local-file";
import {
  memoryDeleteVaultSlot,
  memoryGetVaultSecret,
  memoryListVaultSlots,
  memoryUpdateVaultSlotMetadata,
  memoryUpsertVaultSlot,
} from "./vault/memory";
import { TIERED_PRESET_MODELS } from "./vault/models";
import { maskSecret, normalizeSlotId, type VaultBackend, type VaultSlotRecord } from "./vault/slots";

export { preflightProviderCall, testSecret } from "./vault/key-checks";

let memoryFallbackWarned = false;

function getVaultBackend(): VaultBackend {
  if (hashicorpReady()) {
    return "hashicorp-vault";
  }
  if (localVaultReady()) {
    return "local-encrypted";
  }
  if (!memoryFallbackWarned && process.env.NODE_ENV !== "test" && !process.env.VITEST) {
    memoryFallbackWarned = true;
    console.warn(
      "Mission Control vault running in volatile in-memory mode because MISSION_CONTROL_ADMIN_KEY is not a 64-hex-character key.",
    );
  }
  return "memory";
}

/** What is wrong with the saved keys, in words for the person; null when nothing is. */
export async function vaultProblem(): Promise<string | null> {
  if (getVaultBackend() !== "local-encrypted") return null;
  return localProblem();
}

export async function listVaultSlots(): Promise<VaultSlotRecord[]> {
  const backend = getVaultBackend();
  let slots: VaultSlotRecord[] = [];
  if (backend === "local-encrypted") slots = localListVaultSlots();
  else if (backend === "hashicorp-vault") slots = await vaultListVaultSlots();
  else slots = memoryListVaultSlots();

  const hasOperatorKey = slots.some((s) => s.slot_id === "OPERATOR-API-KEY");
  if (!hasOperatorKey) {
    const fallback = text("INTERNAL_SERVICE_API_KEY");
    if (fallback) {
      slots.push({
        slot_id: "OPERATOR-API-KEY",
        provider: "operator",
        status: "set",
        last_rotated_at: new Date().toISOString(),
        masked_preview: maskSecret(fallback),
        expires_at: null,
        ttl_seconds: null,
        rotation_due: false,
        backend: backend,
      });
    }
  }
  return slots;
}

export async function upsertVaultSlot(
  slotId: string,
  provider: string,
  secret: string,
  model?: string,
): Promise<VaultSlotRecord> {
  const backend = getVaultBackend();
  if (backend === "local-encrypted") return localUpsertVaultSlot(slotId, provider, secret, model);
  if (backend === "hashicorp-vault") return vaultUpsertVaultSlot(slotId, provider, secret, model);
  return memoryUpsertVaultSlot(slotId, provider, secret, model);
}

export async function updateVaultSlotMetadata(
  slotId: string,
  provider: string,
  model?: string,
): Promise<VaultSlotRecord> {
  const backend = getVaultBackend();
  if (backend === "local-encrypted") return localUpdateVaultSlotMetadata(slotId, provider, model);
  if (backend === "hashicorp-vault") return vaultUpdateVaultSlotMetadata(slotId, provider, model);
  return memoryUpdateVaultSlotMetadata(slotId, provider, model);
}

export async function deleteVaultSlot(slotId: string): Promise<boolean> {
  const backend = getVaultBackend();
  if (backend === "local-encrypted") return localDeleteVaultSlot(slotId);
  if (backend === "hashicorp-vault") return vaultDeleteVaultSlot(slotId);
  return memoryDeleteVaultSlot(slotId);
}

export async function getVaultSecret(slotId: string): Promise<string | null> {
  const normalizedSlot = normalizeSlotId(slotId);
  const backend = getVaultBackend();
  let secret: string | null = null;
  if (backend === "local-encrypted") secret = localGetVaultSecret(normalizedSlot);
  else if (backend === "hashicorp-vault") secret = await vaultGetVaultSecret(normalizedSlot);
  else secret = memoryGetVaultSecret(normalizedSlot);

  if (!secret && normalizedSlot === "OPERATOR-API-KEY") {
    const fallback = text("INTERNAL_SERVICE_API_KEY");
    if (fallback) {
      return fallback;
    }
  }
  return secret;
}

// Well-known slot storing the operator's primary-provider selection from
// Settings. Reuses the generic vault-slot abstraction (provider + model,
// same as any other slot) rather than a new storage subsystem; the "secret"
// field is a fixed non-sensitive placeholder since this slot carries routing
// metadata, not a credential.
export const ACTIVE_LLM_ROUTE_SLOT_ID = "ACTIVE-LLM-ROUTE";

export type ActiveLlmRoute = {
  provider: "openai" | "anthropic" | "gemini";
  model: string;
};

/** The operator's selected primary LLM provider/model, or null when unset
 * (callers should fall back to their existing .env-driven default). */
export async function getActiveLlmRoute(): Promise<ActiveLlmRoute | null> {
  const slots = await listVaultSlots();
  const routeSlot = slots.find((slot) => slot.slot_id === ACTIVE_LLM_ROUTE_SLOT_ID);
  if (!routeSlot || routeSlot.status === "missing") {
    return null;
  }
  if (
    routeSlot.provider !== "openai" &&
    routeSlot.provider !== "anthropic" &&
    routeSlot.provider !== "gemini"
  ) {
    return null;
  }
  if (!routeSlot.model) {
    return null;
  }
  return { provider: routeSlot.provider, model: routeSlot.model };
}

export type MissionVaultContext = {
  gemini_api_key: string;
  openai_api_key: string;
  anthropic_api_key: string;
  /** Grok Imagine, the studio's second video model (build-out PR 11). */
  xai_api_key?: string;
  /** Seedance (BytePlus ModelArk), the third video model. */
  seedance_api_key?: string;
  /** ElevenLabs, the studio's sound-effects provider. */
  elevenlabs_api_key?: string;
  llm_provider?: "openai" | "anthropic" | "gemini";
  llm_model?: string;
  agent_routes_json?: string;
};

/** The vault slot for the xAI (Grok Imagine video) key. */
export const XAI_VIDEO_SLOT_ID = "XAI-API-KEY";

/** The vault slot for the BytePlus (Seedance video) key. */
export const SEEDANCE_VIDEO_SLOT_ID = "SEEDANCE-API-KEY";

/** The vault slot for the ElevenLabs (sound effects) key. */
export const ELEVENLABS_SFX_SLOT_ID = "ELEVENLABS-API-KEY";

// Per-role slots: STUDIO-NN-ROLE-API-KEY (and legacy AGENT-* slots from older vaults).
const AGENT_API_KEY_SLOT_PATTERN = /^(STUDIO|AGENT)-.+-API-KEY$/i;

/** Resolves provider keys (including per-role STUDIO-*-API-KEY fallbacks),
 * optional global active route, and explicit per-agent model overrides to
 * forward with mission/PM requests. */
export async function getMissionVaultContext(): Promise<MissionVaultContext> {
  const slots = await listVaultSlots();
  const activeAgentSlots = slots.filter(
    (slot) =>
      AGENT_API_KEY_SLOT_PATTERN.test(slot.slot_id) &&
      (slot.status === "set" || slot.status === "expiring"),
  );

  const resolveProviderKey = async (provider: "gemini" | "openai" | "anthropic"): Promise<string> => {
    const direct = await getVaultSecret(`${provider.toUpperCase()}-API-KEY`);
    if (direct) return direct;
    const candidate = activeAgentSlots.find((slot) => slot.provider === provider);
    if (!candidate) return "";
    return (await getVaultSecret(candidate.slot_id)) || "";
  };

  const [geminiKey, openaiKey, anthropicKey, xaiKey, seedanceKey, elevenlabsKey, activeRoute] = await Promise.all([
    resolveProviderKey("gemini"),
    resolveProviderKey("openai"),
    resolveProviderKey("anthropic"),
    getVaultSecret(XAI_VIDEO_SLOT_ID),
    getVaultSecret(SEEDANCE_VIDEO_SLOT_ID),
    getVaultSecret(ELEVENLABS_SFX_SLOT_ID),
    getActiveLlmRoute(),
  ]);

  const agentRoutes: Record<string, { provider: string; model: string }> = {};
  for (const slot of activeAgentSlots) {
    if (
      (slot.provider === "gemini" || slot.provider === "openai" || slot.provider === "anthropic") &&
      slot.model &&
      !TIERED_PRESET_MODELS.has(slot.model)
    ) {
      const agentId = slot.slot_id.replace(/-API-KEY$/i, "");
      agentRoutes[agentId] = { provider: slot.provider, model: slot.model };
    }
  }

  return {
    gemini_api_key: geminiKey,
    openai_api_key: openaiKey,
    anthropic_api_key: anthropicKey,
    ...(xaiKey ? { xai_api_key: xaiKey } : {}),
    ...(seedanceKey ? { seedance_api_key: seedanceKey } : {}),
    ...(elevenlabsKey ? { elevenlabs_api_key: elevenlabsKey } : {}),
    ...(activeRoute
      ? { llm_provider: activeRoute.provider, llm_model: activeRoute.model }
      : {}),
    ...(Object.keys(agentRoutes).length > 0
      ? { agent_routes_json: JSON.stringify(agentRoutes) }
      : {}),
  };
}
