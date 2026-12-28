/**
 * The definitions of shared_runtime/settings_catalog.py for the console's server and the
 * desktop app. The checks and their words are the ones of shared_runtime/config.py, and
 * tests/fixtures/settings_cases.json is run against both.
 */
import catalog from "./settings-catalog.json";

type Definition = {
  kind: string;
  default: string;
  choices?: string[];
  least?: number;
  most?: number;
  secret?: boolean;
  nearest?: boolean;
  pattern?: string;
  expected?: string;
  ifBad?: string;
  console?: boolean;
};
export type SettingName = keyof typeof catalog.settings;
export type Values = Record<string, string | undefined>;

const SETTINGS = new Map<string, Definition>(Object.entries(catalog.settings));
const RETIRED = new Map<string, string>(Object.entries(catalog.retired));
const FAMILIES = catalog.families.map((family) => new RegExp(`^(?:${family})$`));

const ON = ["1", "true", "yes", "on"];
const OFF = ["0", "false", "no", "off"];
const WHOLE = /^[+-]?[0-9]+$/;
const NUMBER = /^[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?$/;

/** The names nobody reads any more, with the version that stopped. */
export const RETIRED_NAMES: readonly string[] = [...RETIRED.keys()];

export type SettingProblem = {
  name: string;
  /** null for a secret, whose value is never shown. */
  value: string | null;
  problem: string;
  used: string;
  /** Stops a strict console. A name nobody knows does not. */
  stops: boolean;
};

export function sentence({ name, value, problem, used }: Omit<SettingProblem, "stops">): string {
  const shown = value === null ? "" : ` is "${value}"`;
  return `${name}${shown}: ${problem}. ${used[0].toUpperCase()}${used.slice(1)}${used.endsWith("?") ? "" : "."}`;
}

// --- Environments (shared_runtime/environments.py) -------------------------

const ENVIRONMENTS = ["development", "desktop", "staging", "production"];
const ALIASES: Record<string, string> = {
  "": "development", dev: "development", local: "development", test: "development",
  stage: "staging", prod: "production",
};

/** The environment a text means. One nobody knows counts as production. */
export function environmentOf(text: string | undefined): string {
  const name = (text ?? "").trim().toLowerCase();
  const found = ALIASES[name] ?? name;
  return ENVIRONMENTS.includes(found) ? found : "production";
}

function isEnvironment(text: string): boolean {
  const name = text.toLowerCase();
  return ENVIRONMENTS.includes(name) || name in ALIASES;
}

/** A server that others reach: it does not start with weak settings. */
export function isServer(env: Values): boolean {
  return ["staging", "production"].includes(environmentOf(env.ENVIRONMENT));
}

// --- Reading ---------------------------------------------------------------

function definition(name: string): Definition {
  const found = SETTINGS.get(name);
  if (!found) throw new Error(`${name} is not in settings_catalog.py`);
  return found;
}

/** Whether a name is in the catalog: never a word that somebody typed. */
export function isKnownSetting(name: string): boolean {
  return SETTINGS.has(name);
}

/** Whether a setting holds a key or a password. */
export function isSecretSetting(name: string): boolean {
  return Boolean(SETTINGS.get(name)?.secret) || FAMILIES.some((family) => family.test(name));
}

function parsed(setting: Definition, value: string): number | null {
  if (!(setting.kind === "int" ? WHOLE : NUMBER).test(value)) return null;
  const found = Number(value);
  return Number.isFinite(found) ? found : null;
}

function inRange({ least = -Infinity, most = Infinity }: Definition, value: number): number {
  return Math.min(most, Math.max(least, value));
}

export function readText(env: Values, name: SettingName): string {
  return env[name]?.trim() || definition(name).default;
}

export function readNumber(env: Values, name: SettingName): number {
  const setting = definition(name);
  const value = parsed(setting, env[name]?.trim() ?? "");
  if (value === null) return Number(setting.default);
  const nearest = inRange(setting, value);
  return nearest === value || setting.nearest !== false ? nearest : Number(setting.default);
}

/** On or off; null when it is not set and its default is "it depends". */
export function readFlag(env: Values, name: SettingName): boolean | null {
  const value = env[name]?.trim().toLowerCase() ?? "";
  if (ON.includes(value)) return true;
  if (OFF.includes(value)) return false;
  const usual = definition(name).default;
  return usual ? ON.includes(usual) : null;
}

// --- Checking --------------------------------------------------------------

function range({ least, most }: Definition): string {
  if (least !== undefined && most !== undefined) return `from ${least} to ${most}`;
  return least !== undefined ? `${least} or more` : `${most} or less`;
}

function isJsonObject(value: string): boolean {
  try {
    const found: unknown = JSON.parse(value);
    return typeof found === "object" && found !== null && !Array.isArray(found);
  } catch {
    return false;
  }
}

function expectedNumber(setting: Definition, value: string): string | null {
  const found = parsed(setting, value);
  if (found === null) return `it must be a ${setting.kind === "int" ? "whole " : ""}number`;
  return inRange(setting, found) === found ? null : `it must be ${range(setting)}`;
}

function expected(setting: Definition, value: string): string | null {
  switch (setting.kind) {
    case "environment":
      return isEnvironment(value) ? null : `it must be one of ${ENVIRONMENTS.join(", ")}`;
    case "bool":
      return [...ON, ...OFF].includes(value.toLowerCase()) ? null : "it must be on or off";
    case "choice": {
      const choices = setting.choices ?? [];
      const known = choices.some((choice) => choice.toLowerCase() === value.toLowerCase());
      return known ? null : `it must be one of ${choices.join(", ")}`;
    }
    case "json":
      return isJsonObject(value) ? null : "it must be a JSON object";
    case "int":
    case "number":
      return expectedNumber(setting, value);
    default:
      return !setting.pattern || new RegExp(`^(?:${setting.pattern})$`).test(value)
        ? null
        : `it must be ${setting.expected}`;
  }
}

function usedInstead(setting: Definition, value: string): string {
  if (setting.ifBad) return setting.ifBad;
  const found = ["int", "number"].includes(setting.kind) ? parsed(setting, value) : null;
  if (found !== null && setting.nearest !== false) return `${inRange(setting, found)} is used`;
  return `the default is used (${setting.default || "not set"})`;
}

function shown(value: string): string {
  const text = value.split(/\s+/).join(" ").replace(/(:\/\/[^:/@\s]*:)[^@/\s]+(@)/g, "$1***$2");
  return text.length <= 80 ? text : `${text.slice(0, 80)}...`;
}

/** What is wrong with one setting's value, or null. */
export function checkValue(name: string, raw: string): SettingProblem | null {
  const setting = SETTINGS.get(name);
  const value = raw.trim();
  const problem = setting && value ? expected(setting, value) : null;
  if (!setting || !problem) return null;
  return { name, value: setting.secret ? null : shown(value), problem, used: usedInstead(setting, value), stops: true };
}

/**
 * How a setting is set, without its value when that is free text: "on", "3", "gemini",
 * "set", "the default". For a file that someone else may read.
 */
export function describeValue(name: string, raw: string): string | null {
  const setting = SETTINGS.get(name);
  const value = raw.trim();
  if (!setting || !value) return null;
  if (setting.secret) return "set";
  if (value === setting.default) return "the default";
  if (expected(setting, value)) return "a value that can't be used";
  switch (setting.kind) {
    case "bool":
      return ON.includes(value.toLowerCase()) ? "on" : "off";
    case "environment":
      return environmentOf(value);
    case "choice":
      return (setting.choices ?? []).find((choice) => choice.toLowerCase() === value.toLowerCase()) ?? "set";
    case "int":
    case "number":
      return String(parsed(setting, value));
    default:
      return "set";
  }
}

/** How many letters have to change to get from one name to another. */
function distance(from: string, to: string): number {
  let row = Array.from({ length: to.length + 1 }, (_, index) => index);
  for (let i = 1; i <= from.length; i += 1) {
    const next = [i];
    for (let j = 1; j <= to.length; j += 1) {
      next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (from[i - 1] === to[j - 1] ? 0 : 1));
    }
    row = next;
  }
  return row[to.length];
}

/** A STUDIO_ setting nobody reads, with the one that was probably meant. */
export function unknownName(name: string): SettingProblem | null {
  if (!name.startsWith("STUDIO_") || SETTINGS.has(name) || FAMILIES.some((family) => family.test(name))) return null;
  const since = RETIRED.get(name);
  if (since) return { name, value: null, problem: `nothing reads it since ${since}`, used: "remove it", stops: false };
  const near = [...SETTINGS.keys()]
    .map((known) => ({ known, changes: distance(name, known) }))
    .reduce((best, next) => (next.changes < best.changes ? next : best));
  return {
    name,
    value: null,
    problem: "theStudio has no setting of this name",
    used: near.changes <= name.length / 5 ? `did you mean ${near.known}?` : "it has no effect",
    stops: false,
  };
}

/** Every setting that is not used as it was written: the console's own, or all of them. */
export function settingProblems(env: Values, only?: "console"): SettingProblem[] {
  const values = [...SETTINGS]
    .filter(([, setting]) => !only || setting.console)
    .map(([name]) => checkValue(name, env[name] ?? ""));
  const names = Object.keys(env).sort().map(unknownName);
  return [...values, ...names].filter((problem) => problem !== null);
}

// --- Passwords everybody knows ---------------------------------------------

/** The same list as shared_runtime/known_secrets.py; a test compares them. */
export const KNOWN_PASSWORDS: readonly string[] = [
  "admin",
  "changeme",
  "minioadmin",
  "minioadmin123",
  "password",
  "postgres",
  "ratelimit-default",
  "redis",
  "secret",
  "ci-internal-service-key",
  "ci-admin-key",
];

export function isKnownPassword(value: string): boolean {
  const text = value.trim();
  return /^(change[_-]?(me|in)|ci_dev_)/i.test(text) || KNOWN_PASSWORDS.includes(text.toLowerCase());
}
