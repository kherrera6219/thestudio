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

import { isKnownPassword } from "../app/lib/settings-check";
import { SECRET_FAMILY_BY_VAR, randomSecret, upsertEnvValues } from "./env-generator";
import { parseEnvText } from "./factory-stack";
import { isProtectedKey, keysAreReadable, readBackendEnv, type SecretCipher } from "./secrets";

const PLACEHOLDER = /CHANGE_?ME[A-Za-z0-9_+]*/i;

/** It encrypts the saved AI keys: with another value they could not be opened. */
const KEEP = new Set(["MISSION_CONTROL_ADMIN_KEY"]);

type Env = Record<string, string | undefined>;

const isUrl = (key: string) => key.endsWith("_URL");
const familyOf = (key: string) => SECRET_FAMILY_BY_VAR[key] ?? key;

/** The good passwords there are. One can be in several settings: it is kept for all of them. */
function goodPasswords(template: Env, current: Env): Map<string, string> {
  const good = new Map<string, string>();
  for (const [key, example] of Object.entries(template)) {
    const value = current[key];
    if (PLACEHOLDER.test(example ?? "") && !isUrl(key) && value && !isKnownPassword(value)) {
      good.set(familyOf(key), value);
    }
  }
  return good;
}

/** Compose makes its own addresses; one in the file only has to be free of placeholders. */
function isOutdated(key: string, value: string): boolean {
  return isUrl(key) ? PLACEHOLDER.test(value) : !value || isKnownPassword(value);
}

/** Replaces missing and well-known passwords in backend.env. Returns the names it changed. */
export function replaceKnownPasswords(envPath: string, templatePath: string, cipher: SecretCipher): string[] {
  const template = parseEnvText(fs.readFileSync(templatePath, "utf-8"));
  const current = readBackendEnv(envPath, cipher);
  // When Windows cannot open the saved keys, a missing one proves nothing.
  const sure = (key: string) => !isProtectedKey(key) || keysAreReadable(envPath, cipher);

  const chosen = goodPasswords(template, current);
  const changes: Record<string, string> = {};
  for (const [key, example] of Object.entries(template)) {
    if (!PLACEHOLDER.test(example) || KEEP.has(key) || !sure(key)) continue;
    const value = current[key] ?? "";
    if (!isOutdated(key, value)) continue;
    const secret = chosen.get(familyOf(key)) ?? randomSecret();
    chosen.set(familyOf(key), secret);
    changes[key] = (isUrl(key) ? value : example).replace(PLACEHOLDER, secret);
  }
  if (Object.keys(changes).length > 0) upsertEnvValues(envPath, changes);
  return Object.keys(changes);
}
