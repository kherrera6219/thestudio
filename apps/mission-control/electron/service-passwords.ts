/**
 * Gives an installed studio passwords of its own where it still uses a public default.
 *
 * The first-run setup makes a random value for every password it knows. Two gaps are left:
 * a setting that a later version added is not in an older `backend.env`, so compose uses the
 * default from the public repository; and a file made by hand can still hold a placeholder.
 *
 * This only writes the settings, in one step, before the containers are started. The
 * containers follow on their next start: Redis and the object store read their password from
 * their environment, and the database container changes the password inside the existing
 * database first (deploy/postgres/owner-password.sh). So it does not matter when the app or
 * the PC is stopped: the next start continues from the same file.
 */
import fs from "fs";

import { SECRET_FAMILY_BY_VAR, randomSecret, upsertEnvValues } from "./env-generator";
import { parseEnvText } from "./factory-stack";
import { isProtectedKey, keysAreReadable, readBackendEnv, type SecretCipher } from "./secrets";

const PLACEHOLDER = /CHANGE_?ME[A-Za-z0-9_+]*/i;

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

/** It encrypts the saved AI keys: with another value they could not be opened. */
const KEEP = new Set(["MISSION_CONTROL_ADMIN_KEY"]);

/** Replaces missing and well-known passwords in backend.env. Returns the names it changed. */
export function replaceKnownPasswords(envPath: string, templatePath: string, cipher: SecretCipher): string[] {
  const template = parseEnvText(fs.readFileSync(templatePath, "utf-8"));
  const current = readBackendEnv(envPath, cipher);
  // When Windows cannot open the saved keys, a missing one proves nothing.
  const sure = (key: string) => !isProtectedKey(key) || keysAreReadable(envPath, cipher);
  const isUrl = (key: string) => key.endsWith("_URL");

  const chosen = new Map<string, string>();
  for (const key of Object.keys(template)) {
    // One password can be in several settings: the one that is good is kept for all.
    if (PLACEHOLDER.test(template[key]) && !isUrl(key) && current[key] && !isKnownPassword(current[key])) {
      chosen.set(SECRET_FAMILY_BY_VAR[key] ?? key, current[key]);
    }
  }
  const changes: Record<string, string> = {};
  for (const [key, example] of Object.entries(template)) {
    if (!PLACEHOLDER.test(example) || KEEP.has(key) || !sure(key)) continue;
    const value = current[key] ?? "";
    // Compose makes its own addresses; one in the file only has to be free of placeholders.
    const outdated = isUrl(key) ? PLACEHOLDER.test(value) : !value || isKnownPassword(value);
    if (!outdated) continue;
    const family = SECRET_FAMILY_BY_VAR[key] ?? key;
    const secret = chosen.get(family) ?? randomSecret();
    chosen.set(family, secret);
    changes[key] = (isUrl(key) ? value : example).replace(PLACEHOLDER, secret);
  }
  if (Object.keys(changes).length > 0) upsertEnvValues(envPath, changes);
  return Object.keys(changes);
}
