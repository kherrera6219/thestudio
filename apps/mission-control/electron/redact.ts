/**
 * Hides keys, passwords, people's names in folders and email addresses in text for a log.
 *
 * It is a net, not a promise: a log line can hold anything. What leaves this PC with a
 * person's help is built the other way round, from what is known to be harmless
 * (support-file.ts).
 */
import { isKnownPassword, isSecretSetting } from "../app/lib/settings-check";
import { isProtectedKey } from "./secrets";

const HIDDEN = "[hidden]";
/** A shorter value would also hide ordinary words. */
const LEAST = 8;

const RULES: ReadonlyArray<[RegExp, string]> = [
  [/-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)/g, HIDDEN],
  // user:password@ in an address
  [/(:\/\/[^:/@\s]*:)[^@/\s]+(@)/g, `$1${HIDDEN}$2`],
  [/\b(bearer|basic)\s+[\w.~+/=-]{8,}/gi, `$1 ${HIDDEN}`],
  // password=..., "api_key": "..."
  [
    /((?:pass(?:word|wd|phrase)?|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|credential|authorization|cookie)\\?["']?\s*[=:]\s*)(?:\\?"[^"]*"|'[^']*'|[^\s"',;&]+)/gi,
    `$1${HIDDEN}`,
  ],
  [/(--?requirepass\s+)\S+/gi, `$1${HIDDEN}`],
  [/\b(?:sk|pk|rk|xai|ark|gsk|hvs|pat|ghp|gho|ghu|ghs|ghr|github_pat|glpat|xox[abprs])[-_.][\w-]{8,}/g, HIDDEN],
  [/\bAIza[\w-]{20,}/g, HIDDEN],
  [/\beyJ[\w-]{8,}\.[\w-]+(?:\.[\w-]*)?/g, HIDDEN],
  [/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, "[email]"],
  // C:\Users\Name\..., /home/name/..., /Users/name/...; a name may have spaces before a slash
  [/([\\/](?:Users|home)[\\/]{1,2})(?:[^\\/:*?"<>|\r\n]+(?=[\\/])|[^\\/:*?"<>|\s]+)/gi, "$1[user]"],
];

const LONG = /(sha256:)?[A-Za-z0-9_+-]{32,}/g;
const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const SETTING_NAME = /^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+){2,}$/;

/** A long run of letters and digits together is a key until proven otherwise. */
function hideLong(run: string, digest?: string): string {
  if (digest || UUID.test(run) || SETTING_NAME.test(run)) return run;
  return /\d/.test(run) && /[A-Za-z]/.test(run) ? HIDDEN : run;
}

/** The secret values among these settings, also a password inside an address. */
export function secretValues(settings: Record<string, string | undefined>): string[] {
  const found: string[] = [];
  for (const [name, value] of Object.entries(settings)) {
    if (!value) continue;
    const inAddress = /:\/\/[^:/@\s]*:([^@/\s]+)@/.exec(value)?.[1];
    if (inAddress) found.push(inAddress);
    else if (isSecretSetting(name) || isProtectedKey(name)) {
      found.push(value);
      // ORCHESTRATOR_API_KEYS holds several, each with its roles.
      found.push(...value.split(/[:;,|=\s]+/).filter((part) => part.length >= 16));
    }
  }
  return found;
}

export class Masker {
  private known: string[] = [];

  /** Values to hide wherever they appear, whatever they look like. */
  learn(values: Iterable<string | undefined>): void {
    const usable = [...values].filter((value): value is string => Boolean(value && value.length >= LEAST && !isKnownPassword(value)));
    // The longest first, so that no part of one stays.
    this.known = [...new Set([...this.known, ...usable])].sort((a, b) => b.length - a.length);
  }

  /** Whether a text holds one of the values it was told. */
  holdsKnown(text: string): boolean {
    return this.known.some((value) => text.includes(value));
  }

  mask(text: string): string {
    let safe = text;
    for (const value of this.known) safe = safe.replaceAll(value, HIDDEN);
    for (const [rule, instead] of RULES) safe = safe.replace(rule, instead);
    return safe.replace(LONG, hideLong);
  }
}
