/** The providers and models a saved key can name, and what older names are read as. */

export type VaultProvider = "openai" | "anthropic" | "gemini" | "xai" | "seedance" | "elevenlabs" | "github" | "operator";
export type VaultModel =
  | "gpt-6.3-astra"
  | "gpt-6.2-sol"
  | "gpt-6.1-terra"
  | "gpt-6.1-terrea"
  | "gpt-6-luna"
  | "openai-tiered"
  | "claude-fable-5-2"
  | "claude-opus-5-5"
  | "claude-sonnet-5-5"
  | "claude-haiku-5-5"
  | "claude-tiered"
  | "gemini-4-tiered"
  | "gemini-4-carbon"
  | "gemini-4-neon"
  | "gemini-helium"
  | "gemini-4-hydrogen"
  | "gemini-embedding-2"
  | "gemini-embedding-001"
  | "text-embedding-3-large"
  | "text-embedding-3-small";

export const TIERED_PRESET_MODELS = new Set<string>([
  "gemini-4-tiered",
  "openai-tiered",
  "claude-tiered",
]);

// The names a saved key can keep.
const CURRENT_MODELS = new Set<string>([
  "openai-tiered",
  "gpt-6.3-astra",
  "gpt-6.2-sol",
  "gpt-6.1-terra",
  "gpt-6.1-terrea",
  "gpt-6-luna",
  "claude-tiered",
  "claude-fable-5-2",
  "claude-opus-5-5",
  "claude-sonnet-5-5",
  "claude-haiku-5-5",
  "gemini-4-tiered",
  "gemini-4-carbon",
  "gemini-4-neon",
  "gemini-helium",
  "gemini-4-hydrogen",
  "gemini-embedding-2",
  "gemini-embedding-001",
  "text-embedding-3-large",
  "text-embedding-3-small",
] satisfies VaultModel[]);

const CURRENT_OPENAI_MODEL: VaultModel = "gpt-6.1-terrea";
export const CURRENT_ANTHROPIC_MODEL: VaultModel = "claude-opus-5-5";
export const CURRENT_GEMINI_MODEL: VaultModel = "gemini-4-tiered";

// Replaced names, read as the present ones: a stored pin follows the tiered routing unless
// the operator chose one of the current models. Old vaults keep these names for good.
const REPLACED_MODELS = new Map<string, VaultModel>([
  ["gpt-5.5", CURRENT_OPENAI_MODEL],
  ["gpt-5.6", CURRENT_OPENAI_MODEL],
  ["claude-opus-4-8", CURRENT_ANTHROPIC_MODEL],
  ["claude-ops-5.5", CURRENT_ANTHROPIC_MODEL],
  ["claude-opus-5.5", CURRENT_ANTHROPIC_MODEL],
  ["gemini-3.5-flash", CURRENT_GEMINI_MODEL],
  ["gemini-3.6-flash", CURRENT_GEMINI_MODEL],
  ["gemini-3.7-flash", CURRENT_GEMINI_MODEL],
  ["gemini-3.8-flash", CURRENT_GEMINI_MODEL],
  ["gemini-4-argon", CURRENT_GEMINI_MODEL],
  ["gemini-4-helium", "gemini-helium"],
]);

const DEFAULT_MODELS: Partial<Record<VaultProvider, VaultModel>> = {
  openai: CURRENT_OPENAI_MODEL,
  anthropic: CURRENT_ANTHROPIC_MODEL,
  gemini: CURRENT_GEMINI_MODEL,
};

const PROVIDERS = new Set<string>([
  "openai",
  "anthropic",
  "gemini",
  "xai",
  "seedance",
  "elevenlabs",
  "github",
] satisfies VaultProvider[]);

export function normalizeProvider(value: string): VaultProvider {
  const candidate = value.toLowerCase();
  return PROVIDERS.has(candidate) ? (candidate as VaultProvider) : "operator";
}

export function normalizeModel(value: string | undefined, provider: VaultProvider): VaultModel | undefined {
  const candidate = (value ?? "").trim();
  if (CURRENT_MODELS.has(candidate)) return candidate as VaultModel;
  return REPLACED_MODELS.get(candidate) ?? DEFAULT_MODELS[provider];
}
