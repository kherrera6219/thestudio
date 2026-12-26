import { randomBytes } from "crypto";
import fs from "fs";

// Generates a working .env for the bundled installer stack from the
// checked-in .env.example template (bundled as an extraResource -- see
// package.json "build.extraResources"). Every CHANGE_ME_* placeholder is
// replaced with a freshly generated random value; secrets that must be
// identical everywhere they appear (e.g. the Postgres password embedded in
// three different connection strings) share one generated value via the
// secretFamily key below, while secrets that happen to share the same
// placeholder *text* in the template but are semantically independent
// (INTERNAL_SERVICE_API_KEY vs MCP_API_KEY) get distinct values.
//
// LLM provider keys (GEMINI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY) are
// intentionally left blank here -- the first-run setup wizard fills in
// whichever the operator provides before the generated .env is written.

function randomHex(bytes: number): string {
  return randomBytes(bytes).toString("hex");
}

/**
 * Every generated secret is 32 bytes (64 hex chars) -- what the template asks
 * for (`openssl rand -hex 32`) and exactly what Mission Control's vault
 * requires of MISSION_CONTROL_ADMIN_KEY, its AES-256 key. 24-byte values made
 * the vault refuse to encrypt, so saved provider keys never persisted.
 */
const SECRET_BYTES = 32;

export function randomSecret(): string {
  return randomHex(SECRET_BYTES);
}

// Maps an env var name to a secretFamily id. Vars sharing a family get the
// exact same generated value (required for connection strings that embed a
// password also set as its own separate var); vars with a unique family id
// (even ones sharing template placeholder text) get an independent value.
export const SECRET_FAMILY_BY_VAR: Record<string, string> = {
  REDIS_URL: "redis_password",
  REDIS_PASSWORD: "redis_password",
  // The running studio's limited account; the owner's password is a different one.
  POSTGRES_URL: "postgres_app_password",
  POSTGRES_APP_PASSWORD: "postgres_app_password",
  POSTGRES_PASSWORD: "postgres_password",
  MIGRATION_POSTGRES_URL: "postgres_password",
  GRAFANA_ADMIN_PASSWORD: "grafana_admin_password",
  MISSION_CONTROL_ADMIN_KEY: "mission_control_admin_key",
  MISSION_CONTROL_SESSION_SECRET: "mission_control_session_secret",
  VAULT_ADMIN_KEY: "vault_admin_key",
  ORCHESTRATOR_ADMIN_API_KEY: "orchestrator_admin_api_key",
  ORCHESTRATOR_READONLY_API_KEY: "orchestrator_readonly_api_key",
  // These two must differ. ORCHESTRATOR_API_KEYS gives its key only the roles
  // listed beside it, so reusing the internal key there strips the "internal"
  // role and the orchestrator refuses every request the gateway forwards. The
  // gateway accepts INTERNAL_SERVICE_API_KEY (Mission Control's fallback
  // caller key) without it being on that list.
  ORCHESTRATOR_API_KEYS: "operator_key",
  INTERNAL_SERVICE_API_KEY: "internal_service_api_key",
  MCP_API_KEY: "mcp_api_key",
  APPROVAL_HMAC_SECRET: "approval_hmac_secret",
  RATE_LIMIT_HMAC_KEY: "rate_limit_hmac_key",
};

export type LlmProviderKeys = {
  gemini?: string;
  openai?: string;
  anthropic?: string;
};

/** Reads the bundled .env.example, substitutes every CHANGE_ME_* placeholder
 * with a generated (or, for LLM keys, operator-supplied) value, and writes
 * the result to outputEnvPath. Desktop startup adds the private TLS
 * mount paths to this file with upsertEnvValues (see main.ts). */
export function generateEnvFile(options: {
  templatePath: string;
  outputEnvPath: string;
  llmKeys: LlmProviderKeys;
}): void {
  const template = fs.readFileSync(options.templatePath, "utf-8");
  fs.writeFileSync(options.outputEnvPath, renderEnv(template, options.llmKeys), { mode: 0o600 });
}

/** The template with fresh secrets and the given AI provider keys filled in. */
export function renderEnv(template: string, llmKeys: LlmProviderKeys): string {
  const secretValues = new Map<string, string>();

  const lines = template.split("\n").map((line) => {
    const eqIndex = line.indexOf("=");
    if (eqIndex === -1 || line.trim().startsWith("#")) {
      return line;
    }
    const key = line.slice(0, eqIndex).trim();

    if (line.includes("CHANGE_ME")) {
      const family = SECRET_FAMILY_BY_VAR[key];
      if (!family) {
        // Unrecognized CHANGE_ME var -- generate a unique value keyed by
        // the var name itself rather than silently leaving a placeholder.
        const value = secretValues.get(key) ?? randomHex(SECRET_BYTES);
        secretValues.set(key, value);
        // Bounded to letters/digits/underscore/plus so this stops at the
      // placeholder token itself instead of greedily consuming the rest of
      // a connection-string line (e.g. REDIS_URL's trailing @redis:6380/0).
      return line.replace(/CHANGE_ME[A-Za-z0-9_+]*/, value);
      }
      let value = secretValues.get(family);
      if (!value) {
        value = randomHex(SECRET_BYTES);
        secretValues.set(family, value);
      }
      // Bounded to letters/digits/underscore/plus so this stops at the
      // placeholder token itself instead of greedily consuming the rest of
      // a connection-string line (e.g. REDIS_URL's trailing @redis:6380/0).
      return line.replace(/CHANGE_ME[A-Za-z0-9_+]*/, value);
    }

    if (key === "GEMINI_API_KEY" && llmKeys.gemini) {
      return `GEMINI_API_KEY=${llmKeys.gemini}`;
    }
    if (key === "OPENAI_API_KEY" && llmKeys.openai) {
      return `OPENAI_API_KEY=${llmKeys.openai}`;
    }
    if (key === "ANTHROPIC_API_KEY" && llmKeys.anthropic) {
      return `ANTHROPIC_API_KEY=${llmKeys.anthropic}`;
    }
    if (key === "LLM_PROVIDER") {
      const provider = llmKeys.gemini
        ? "gemini"
        : llmKeys.openai
          ? "openai"
          : llmKeys.anthropic
            ? "anthropic"
            : "gemini";
      return `LLM_PROVIDER=${provider}`;
    }

    return line;
  });

  return lines.join("\n");
}

/**
 * Sets KEY=value lines in an existing .env, replacing a key where it appears
 * and appending it where it does not. Every other line -- including the
 * generated secrets -- is left byte-for-byte alone.
 *
 * Used on every start for values that must track the installed app rather
 * than the moment of first install: the image tag (an upgraded app must run
 * the images released with it) and host paths. Values must be single-line;
 * anything else is refused rather than written into a file compose parses.
 */
export function upsertEnvValues(envPath: string, values: Record<string, string>): void {
  for (const [key, value] of Object.entries(values)) {
    if (!/^[A-Z][A-Z0-9_]*$/.test(key) || /[\r\n]/.test(value)) {
      throw new Error(`refusing to write env entry ${key}`);
    }
  }
  const original = fs.existsSync(envPath) ? fs.readFileSync(envPath, "utf-8") : "";
  const newline = original.includes("\r\n") ? "\r\n" : "\n";
  const pending = new Set(Object.keys(values));
  const lines = original.length ? original.split(/\r?\n/) : [];
  const updated = lines.map((line) => {
    const eq = line.indexOf("=");
    if (eq === -1 || line.trimStart().startsWith("#")) return line;
    const key = line.slice(0, eq).trim();
    if (!(key in values)) return line;
    // A key can be in the file twice, and the last one counts: change them all.
    pending.delete(key);
    return `${key}=${values[key]}`;
  });
  while (updated.length && updated[updated.length - 1] === "") updated.pop();
  for (const key of pending) updated.push(`${key}=${values[key]}`);
  writeEnvFile(envPath, updated.join(newline) + newline);
}

/** Never half a file: it holds the only readable copy of the database's password. */
export function writeEnvFile(envPath: string, text: string): void {
  const partial = `${envPath}.partial`;
  fs.writeFileSync(partial, text, { mode: 0o600, flush: true });
  try {
    fs.renameSync(partial, envPath);
  } catch {
    // Windows refuses while another program, such as a virus scanner, reads the file.
    fs.writeFileSync(envPath, text, { mode: 0o600, flush: true });
    fs.rmSync(partial, { force: true });
  }
}

/** Model-selection keys that ship with each release. */
export const RELEASE_MODEL_KEYS = [
  "GEMINI_MODEL",
  "OPENAI_MODEL",
  "ANTHROPIC_MODEL",
  "GEMINI_TIMEOUT_SECONDS",
] as const;

/**
 * Reads the release's default model ids from the bundled .env.example so an
 * upgraded app can push them into an existing backend.env. Without this the
 * models chosen on first install stay pinned forever: a model upgrade never
 * reached installed users (found 2026-11-13 -- the stack still ran
 * gemini-3.8-flash after the move to gemini-4-argon). Operator choices are
 * made in the Settings vault, not in this file.
 */
export function releaseModelDefaults(templatePath: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of fs.readFileSync(templatePath, "utf-8").split(/\r?\n/)) {
    const eq = line.indexOf("=");
    if (eq === -1 || line.trimStart().startsWith("#")) continue;
    const key = line.slice(0, eq).trim();
    const value = line.slice(eq + 1).trim();
    if ((RELEASE_MODEL_KEYS as readonly string[]).includes(key) && /^[A-Za-z0-9._-]+$/.test(value)) {
      out[key] = value;
    }
  }
  return out;
}
