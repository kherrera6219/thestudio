export type ModelOption = {
  label: string;
  provider: "openai" | "anthropic" | "gemini";
  model:
    | "gpt-6.3-astra"
    | "gpt-6.2-sol"
    | "gpt-6.1-terra"
    | "gpt-6.1-terrea"
    | "gpt-6-luna"
    | "gpt-5.6"
    | "openai-tiered"
    | "claude-fable-5-2"
    | "claude-opus-5-5"
    | "claude-sonnet-5-5"
    | "claude-haiku-5-5"
    | "claude-ops-5.5"
    | "claude-opus-5.5"
    | "claude-opus-4-8"
    | "claude-tiered"
    | "gemini-4-tiered"
    | "gemini-4-carbon"
    | "gemini-4-neon"
    | "gemini-4-helium"
    | "gemini-helium"
    | "gemini-4-hydrogen"
    | "gemini-4-argon"
    | "gemini-3.8-flash";
  endpoint: string;
  tier?: "T1" | "T2" | "T3" | "T4" | "Preset";
  effort: "high";
};

export const ROUTING_PRESETS = ["Gemini Tiered", "OpenAI Tiered", "Claude Tiered", "Custom"] as const;

export const MODEL_OPTIONS: ModelOption[] = [
  {
    label: "Gemini 4 Tiered (Carbon / Neon / Hydrogen)",
    provider: "gemini",
    model: "gemini-4-tiered",
    endpoint: "Role-tiered: Carbon (5) · Neon (27) · Hydrogen (11)",
    tier: "Preset",
    effort: "high",
  },
  {
    label: "OpenAI Tiered (Astra / Sol / Luna)",
    provider: "openai",
    model: "openai-tiered",
    endpoint: "Role-tiered: Astra (5) · Sol (27) · Luna (11)",
    tier: "Preset",
    effort: "high",
  },
  {
    label: "Claude Tiered (Fable / Opus / Haiku)",
    provider: "anthropic",
    model: "claude-tiered",
    endpoint: "Role-tiered: Fable (5) · Opus (27) · Haiku (11)",
    tier: "Preset",
    effort: "high",
  },
  {
    label: "Gemini 4 Carbon (T1)",
    provider: "gemini",
    model: "gemini-4-carbon",
    endpoint: "POST /v1beta/models/gemini-4-carbon:generateContent",
    tier: "T1",
    effort: "high",
  },
  {
    label: "Gemini 4 Neon (T2)",
    provider: "gemini",
    model: "gemini-4-neon",
    endpoint: "POST /v1beta/models/gemini-4-neon:generateContent",
    tier: "T2",
    effort: "high",
  },
  {
    label: "Gemini 4 Helium (T3)",
    provider: "gemini",
    model: "gemini-4-helium",
    endpoint: "POST /v1beta/models/gemini-4-helium:generateContent",
    tier: "T3",
    effort: "high",
  },
  {
    label: "Gemini 4 Hydrogen (T4)",
    provider: "gemini",
    model: "gemini-4-hydrogen",
    endpoint: "POST /v1beta/models/gemini-4-hydrogen:generateContent",
    tier: "T4",
    effort: "high",
  },
  {
    label: "GPT-6.3 Astra (T1)",
    provider: "openai",
    model: "gpt-6.3-astra",
    endpoint: "POST /v1/responses",
    tier: "T1",
    effort: "high",
  },
  {
    label: "GPT-6.2 Sol (T2)",
    provider: "openai",
    model: "gpt-6.2-sol",
    endpoint: "POST /v1/responses",
    tier: "T2",
    effort: "high",
  },
  {
    label: "GPT-6.1 Terra (T3)",
    provider: "openai",
    model: "gpt-6.1-terra",
    endpoint: "POST /v1/responses",
    tier: "T3",
    effort: "high",
  },
  {
    label: "GPT-6 Luna (T4)",
    provider: "openai",
    model: "gpt-6-luna",
    endpoint: "POST /v1/responses",
    tier: "T4",
    effort: "high",
  },
  {
    label: "Claude Fable 5.2 (T1)",
    provider: "anthropic",
    model: "claude-fable-5-2",
    endpoint: "POST /v1/messages",
    tier: "T1",
    effort: "high",
  },
  {
    label: "Claude Opus 5.5 (T2)",
    provider: "anthropic",
    model: "claude-opus-5-5",
    endpoint: "POST /v1/messages",
    tier: "T2",
    effort: "high",
  },
  {
    label: "Claude Sonnet 5.5 (T3)",
    provider: "anthropic",
    model: "claude-sonnet-5-5",
    endpoint: "POST /v1/messages",
    tier: "T3",
    effort: "high",
  },
  {
    label: "Claude Haiku 5.5 (T4)",
    provider: "anthropic",
    model: "claude-haiku-5-5",
    endpoint: "POST /v1/messages",
    tier: "T4",
    effort: "high",
  },
];

export const DEFAULT_MODEL_OPTION = MODEL_OPTIONS[0];

// NOTE: a stored model that is not in MODEL_OPTIONS renders as the default
// rather than as itself, so this page can show "Gemini 3.8 Flash" while the
// vault holds something else entirely — which is exactly how a stale 3.5 pin
// went unnoticed while it routed every live mission. The vault now migrates
// superseded revisions on read (see normalizeModel), so this fallback should
// only ever see genuinely unknown values; keep that migration in step with
// MODEL_OPTIONS whenever an option is retired.
export function modelOptionFor(model: string | null | undefined): ModelOption {
  const normalized =
    model === "gpt-6.1-terrea"
      ? "gpt-6.1-terra"
      : model === "gemini-helium"
        ? "gemini-4-helium"
        : model;
  return MODEL_OPTIONS.find((option) => option.model === normalized) ?? DEFAULT_MODEL_OPTION;
}

// Studio roles on the flagship and economy tiers (studio/roster.py STUDIO_MODEL_TIER);
// every other role is on the advanced tier.
const GEMINI_CARBON_AGENT_IDS = new Set([
  "STUDIO-02-DIRECTOR",
  "STUDIO-04-SCRIPT-EDITOR",
  "STUDIO-10-ART-REVIEWER",
  "STUDIO-15-CONTINUITY",
  "STUDIO-22-MIX-REVIEWER",
  "STUDIO-30-LEGAL",
  "STUDIO-31-SAFETY",
  "STUDIO-36-CREATIVE-QC",
]);

const GEMINI_HYDROGEN_AGENT_IDS = new Set([
  "STUDIO-21-POST-SUPERVISOR",
  "STUDIO-23-VOICE",
  "STUDIO-24-COMPOSER",
  "STUDIO-25-SOUND-EFFECTS",
  "STUDIO-27-COLORIST",
  "STUDIO-28-TITLES",
  "STUDIO-29-LINE-PRODUCER",
  "STUDIO-32-ARCHIVIST",
  "STUDIO-33-VERSION-KEEPER",
  "STUDIO-34-RENDER-WRANGLER",
  "STUDIO-35-TECHNICAL-QC",
  "STUDIO-37-PACKAGER",
  "STUDIO-38-AUDIENCE",
]);

// Static studio roster: fallback when the orchestrator is offline.
export const STATIC_AGENT_SLOTS: Array<{
  agentId: string;
  name: string;
  provider: string;
  model: string;
}> = [
  ["STUDIO-01-PRODUCER", "Producer"],
  ["STUDIO-02-DIRECTOR", "Director"],
  ["STUDIO-03-HEAD-WRITER", "Head Writer"],
  ["STUDIO-04-SCRIPT-EDITOR", "Script Editor"],
  ["STUDIO-05-SCREENWRITER", "Screenwriter"],
  ["STUDIO-06-DIALOGUE", "Dialogue Writer"],
  ["STUDIO-07-HOOK-WRITER", "Hook Writer"],
  ["STUDIO-08-RESEARCHER", "Researcher"],
  ["STUDIO-09-PRODUCTION-DESIGNER", "Production Designer"],
  ["STUDIO-10-ART-REVIEWER", "Art Reviewer"],
  ["STUDIO-11-CHARACTER-DESIGNER", "Character Designer"],
  ["STUDIO-12-ENVIRONMENT-DESIGNER", "Environment Designer"],
  ["STUDIO-13-STORYBOARD", "Storyboard Artist"],
  ["STUDIO-14-DP", "Director of Photography"],
  ["STUDIO-15-CONTINUITY", "Continuity Reviewer"],
  ["STUDIO-16-SHOT-PHOTOREAL", "Shot Specialist: Photoreal"],
  ["STUDIO-17-SHOT-STYLIZED", "Shot Specialist: Stylized"],
  ["STUDIO-18-SHOT-ANIMATION", "Shot Specialist: Animation"],
  ["STUDIO-19-PERFORMANCE", "Performance and Lip Sync"],
  ["STUDIO-20-VFX", "VFX Specialist"],
  ["STUDIO-21-POST-SUPERVISOR", "Post Supervisor"],
  ["STUDIO-22-MIX-REVIEWER", "Mix Reviewer"],
  ["STUDIO-23-VOICE", "Voice Casting"],
  ["STUDIO-24-COMPOSER", "Composer"],
  ["STUDIO-25-SOUND-EFFECTS", "Sound Effects"],
  ["STUDIO-26-EDITOR", "Editor"],
  ["STUDIO-27-COLORIST", "Colorist"],
  ["STUDIO-28-TITLES", "Titles and Captions"],
  ["STUDIO-29-LINE-PRODUCER", "Line Producer"],
  ["STUDIO-30-LEGAL", "Legal and Clearances"],
  ["STUDIO-31-SAFETY", "Safety"],
  ["STUDIO-32-ARCHIVIST", "Archivist"],
  ["STUDIO-33-VERSION-KEEPER", "Version Keeper"],
  ["STUDIO-34-RENDER-WRANGLER", "Render Wrangler"],
  ["STUDIO-35-TECHNICAL-QC", "Technical QC"],
  ["STUDIO-36-CREATIVE-QC", "Creative QC"],
  ["STUDIO-37-PACKAGER", "Platform Packager"],
  ["STUDIO-38-AUDIENCE", "Audience Analyst"],
].map(([agentId, name]) => ({
  agentId,
  name,
  provider: "gemini",
  model: GEMINI_CARBON_AGENT_IDS.has(agentId)
    ? "gemini-4-carbon"
    : GEMINI_HYDROGEN_AGENT_IDS.has(agentId)
      ? "gemini-4-hydrogen"
      : "gemini-4-neon",
}));
