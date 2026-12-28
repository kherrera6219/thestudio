/** The rows of the key table: every role and service that can have a key, with what is saved for it. */
import { keyName, modelName, providerName } from "../../lib/names";
import { STATIC_AGENT_SLOTS } from "../../lib/model-options";
import type { OperationsAgentIntegrationsSnapshot } from "../../lib/types";

/** What /api/vault says about a saved key. The key itself never leaves the server. */
export type SavedKey = {
  slot_id: string;
  provider: string;
  model?: string;
  status: "set" | "expiring" | "expired" | "missing";
  last_rotated_at: string | null;
  masked_preview: string | null;
  expires_at: string | null;
  ttl_seconds: number | null;
  rotation_due: boolean;
};

export type KeyRow = {
  slotId: string;
  /** What the person reads: "Screenwriter key". */
  name: string;
  provider: string;
  model: string;
  status: SavedKey["status"] | "loading";
  lastRotatedAt: string | null;
  maskedPreview: string | null;
  expiresAt: string | null;
  rotationDue: boolean;
};

const ROLE_KEY = /^(STUDIO|AGENT)-.+-API-KEY$/i;

/** Whether a key belongs to one role of the crew, and so has a model of its own. */
export const isRoleKey = (slotId: string): boolean => ROLE_KEY.test(slotId);

const SERVICE_KEYS = [
  // Grok Imagine, the studio's second video model (build-out PR 11).
  { slotId: "XAI-API-KEY", provider: "xai", model: "grok-imagine-video-1.5" },
  // Seedance, the third video model (BytePlus ModelArk).
  { slotId: "SEEDANCE-API-KEY", provider: "seedance", model: "dreamina-seedance-2-6-261215" },
  // Sound effects under each shot (ElevenLabs).
  { slotId: "ELEVENLABS-API-KEY", provider: "elevenlabs", model: "eleven_text_to_sound_v3" },
];

const GITHUB_KEY = { slotId: "GITHUB-TOKEN", provider: "github", model: "repo-scope" };

const PRESETS = ["gemini-4-tiered", "openai-tiered", "claude-tiered"];
const LANGUAGE_MODELS = ["gemini", "openai", "anthropic"];

/** Whether the person chose a model for this role, rather than the studio's own choice. */
function choseModel(saved: SavedKey | undefined): saved is SavedKey & { model: string } {
  return Boolean(
    saved?.model &&
      saved.status !== "missing" &&
      !PRESETS.includes(saved.model) &&
      LANGUAGE_MODELS.includes(saved.provider),
  );
}

export function keyRows(
  snapshot: OperationsAgentIntegrationsSnapshot | null,
  savedKeys: SavedKey[],
  loaded: boolean,
): KeyRow[] {
  const byId = new Map(savedKeys.map((saved) => [saved.slot_id.toUpperCase(), saved]));

  const row = (slotId: string, provider: string, model: string): KeyRow => {
    const saved = byId.get(slotId.toUpperCase());
    return {
      slotId,
      name: keyName(slotId),
      provider,
      model,
      status: loaded ? (saved?.status ?? "missing") : "loading",
      lastRotatedAt: saved?.last_rotated_at ?? null,
      maskedPreview: saved?.masked_preview ?? null,
      expiresAt: saved?.expires_at ?? null,
      rotationDue: saved?.rotation_due ?? false,
    };
  };

  // Without the studio, the roster built into the console.
  const roles = snapshot
    ? snapshot.agents.map((agent) => ({
        agentId: agent.agent_id,
        provider: String(agent.llm_recommendation.provider ?? "operator"),
        model: String(agent.llm_recommendation.model ?? "n/a"),
      }))
    : STATIC_AGENT_SLOTS;

  const roleRows = roles.map(({ agentId, provider, model }) => {
    const slotId = `${agentId}-API-KEY`;
    const saved = byId.get(slotId.toUpperCase());
    // A model the person chose sticks at once; anything else follows the live routing.
    return choseModel(saved) ? row(slotId, saved.provider, saved.model) : row(slotId, provider, model);
  });
  const serviceRows = SERVICE_KEYS.map(({ slotId, provider, model }) =>
    row(slotId, provider, byId.get(slotId)?.model ?? model),
  );
  const github = row(GITHUB_KEY.slotId, GITHUB_KEY.provider, GITHUB_KEY.model);

  return [...roleRows, ...serviceRows, github].sort((left, right) => left.slotId.localeCompare(right.slotId));
}

/** The rows with these words in a name, a provider, a model or one of their codes. */
export function matchingRows(rows: KeyRow[], words: string): KeyRow[] {
  const wanted = words.trim().toLowerCase();
  if (!wanted) return rows;
  return rows.filter(({ slotId, name, provider, model }) =>
    [slotId, name, provider, providerName(provider), model, modelName(model)].some((text) =>
      text.toLowerCase().includes(wanted),
    ),
  );
}

type Badge = { words: string; tone: "healthy" | "warning" | "critical" | "neutral" };

export const KEY_BADGES: Record<KeyRow["status"], Badge> = {
  loading: { words: "Checking…", tone: "neutral" },
  set: { words: "Set", tone: "healthy" },
  expiring: { words: "Change soon", tone: "warning" },
  expired: { words: "Expired", tone: "critical" },
  missing: { words: "Missing", tone: "critical" },
};
