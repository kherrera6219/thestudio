/**
 * The names a person reads for what the studio stores as codes: keys, roles, providers, models,
 * services and message lanes. What is stored and sent stays the code; components/technical-name.tsx
 * shows it as well for someone who asks for it.
 */
import { MODEL_OPTIONS, STATIC_AGENT_SLOTS } from "./model-options";
import { plainName } from "./producer";
import { SERVICE_LABELS } from "./service-names";

const ROLES = new Map(STATIC_AGENT_SLOTS.map(({ agentId, name }) => [agentId, name]));

/** A code in words: "xai-video" is "Xai video". For what has no better name. */
const inWords = (code: string): string => plainName(code.replaceAll("-", " "));

/** STUDIO-05-SCREENWRITER is the Screenwriter. */
export function roleName(agentId: string): string {
  const id = agentId.trim().toUpperCase();
  return ROLES.get(id) ?? inWords(id.replace(/^(STUDIO|AGENT)-(\d+-)?/, ""));
}

const PROVIDERS: Record<string, string> = {
  gemini: "Google Gemini",
  openai: "OpenAI",
  anthropic: "Anthropic Claude",
  xai: "xAI",
  seedance: "BytePlus Seedance",
  elevenlabs: "ElevenLabs",
  github: "GitHub",
  operator: "theStudio",
};

export function providerName(provider: string): string {
  return PROVIDERS[provider.trim().toLowerCase()] ?? inWords(provider);
}

const KEYS: Record<string, string> = {
  "XAI-API-KEY": "xAI video key",
  "SEEDANCE-API-KEY": "Seedance video key",
  "ELEVENLABS-API-KEY": "ElevenLabs sound effects key",
  "GITHUB-TOKEN": "GitHub key",
  "ACTIVE-LLM-ROUTE": "Main language model",
  "OPERATOR-API-KEY": "Console key",
};

/** The slot STUDIO-05-SCREENWRITER-API-KEY holds the "Screenwriter key". */
export function keyName(slotId: string): string {
  const slot = slotId.trim().toUpperCase();
  const [, holder] = /^(.+)-API-KEY$/.exec(slot) ?? [];
  if (KEYS[slot] || !holder) return KEYS[slot] ?? inWords(slot);
  return `${/^(STUDIO|AGENT)-/.test(holder) ? roleName(holder) : providerName(holder)} key`;
}

const MODELS: Record<string, string> = {
  ...Object.fromEntries(MODEL_OPTIONS.map(({ model, label }) => [model, label.replace(/ \([^)]*\)$/, "")])),
  "gpt-6.1-terrea": "GPT-6.1 Terra",
  "gemini-omni-video": "Gemini Omni video",
  "grok-imagine-video-1.5": "Grok Imagine 1.5",
  "dreamina-seedance-2-6-261215": "Seedance 2.6",
  "eleven_text_to_sound_v3": "ElevenLabs sound effects 3",
  "repo-scope": "Reads and writes code",
};

/** A model as its maker writes it, as far as the code tells: "nano-banana-2" is "Nano Banana 2". */
export function modelName(model: string): string {
  const known = MODELS[model];
  if (known || model === "n/a") return known ?? model;
  return model
    .split(/[-_]/)
    .map((part) => (/^(gpt|tts|ai)$/i.test(part) ? part.toUpperCase() : part.charAt(0).toUpperCase() + part.slice(1)))
    .join(" ");
}

/** What made a file: "Google Gemini, Nano Banana 2". */
export function madeWith(provider: string | null | undefined, model: string | null | undefined): string {
  return [provider && providerName(provider), model && modelName(model)].filter(Boolean).join(", ");
}

const PARTS: Record<string, string> = {
  ...SERVICE_LABELS,
  console: SERVICE_LABELS["mission-control"],
  "orchestrator-runtime": SERVICE_LABELS.orchestrator,
  studio: SERVICE_LABELS.orchestrator,
  "production-pipeline": "A production",
};

/** Any part of the studio that reports something. */
export function serviceName(service: string): string {
  return PARTS[service] ?? (/^(STUDIO|AGENT)-/.test(service) ? roleName(service) : inWords(service));
}

/** The lanes of the crew's message bus, by what they carry. */
const LANES: Record<string, string> = {
  ALPHA: "Orders",
  BETA: "Work",
  DELTA: "Reviews",
  SIGMA: "Knowledge",
  OMEGA: "Your decisions",
  RHO: "Traffic",
};

export function laneName(lane: string): string {
  return LANES[lane.toUpperCase()] ?? inWords(lane);
}

/** What the studio's database keeps, table by table. */
const TABLES: Record<string, string> = {
  productions: "Productions",
  production_scenes: "Scenes",
  production_shots: "Shots",
  production_takes: "Takes",
  production_assets: "Media files",
  studio_spend_reservations: "Money spent or set aside",
  studio_audit: "Who approved what",
  studio_benchmark_runs: "Benchmark runs",
  knowledge_packs: "Playbooks",
  knowledge_revisions: "Versions of playbooks",
  knowledge_documents: "Pages of playbooks",
  agent_action_events: "What the crew did",
  llm_usage_events: "Calls to language models",
};

export function tableName(table: string): string {
  return TABLES[table] ?? inWords(table);
}

const SETTINGS: Record<string, string> = {
  STUDIO_MONTHLY_CAP_USD: "Monthly cap in dollars",
  STUDIO_MEDIA_PROVIDER: "Media provider",
  STUDIO_VIDEO_ROUTES: "Video provider for each kind of shot",
  STUDIO_COMPARE_TAKES: "Kinds of shots filmed twice to compare",
  STUDIO_RATES_JSON: "Prices",
  STUDIO_GEMINI_IMAGE_MODEL: "Image model",
  STUDIO_GEMINI_VIDEO_MODEL: "Video model",
  STUDIO_GEMINI_VOICE_MODEL: "Voice model",
  STUDIO_GEMINI_MUSIC_MODEL: "Music model",
  STUDIO_XAI_VIDEO_MODEL: "xAI video model",
  STUDIO_SEEDANCE_VIDEO_MODEL: "Seedance video model",
  LLM_PROVIDER: "Language model provider",
  GEMINI_MODEL: "Gemini language model",
  OPENAI_MODEL: "OpenAI language model",
  ANTHROPIC_MODEL: "Claude language model",
};

/** A setting that decides on spending, as the log of decisions names it. */
export function settingName(name: string): string {
  return SETTINGS[name] ?? inWords(name);
}
