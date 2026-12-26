/**
 * Keeps the keys of the installed studio encrypted with the person's Windows account.
 *
 * `backend.env` used to hold them as plain text. Now it keeps only settings and the
 * passwords of the local database services; everything that opens an account elsewhere,
 * the saved keys, or the studio's own API moves to `backend.secrets`, which Windows can
 * decrypt only for the same person on the same PC. Docker gets the values through the
 * environment of the `docker compose` call.
 *
 * The service passwords stay readable on purpose: docker compose and the uninstaller need
 * them in this file, and they only open ports on this PC.
 */
import fs from "fs";
import path from "path";

import { renderEnv, upsertEnvValues } from "./env-generator";
import { parseEnvText } from "./factory-stack";

export type SecretCipher = {
  isAvailable: () => boolean;
  encrypt: (text: string) => Buffer;
  decrypt: (data: Buffer) => string;
};

const PROTECTED =
  /(_API_KEYS?(_[A-Z]+)?|_ADMIN_KEY|_HMAC_SECRET|_HMAC_KEY|_SESSION_SECRET|_SHARED_SECRET|_SECRET_ID|_TOKEN)$/;

export function isProtectedKey(name: string): boolean {
  return PROTECTED.test(name);
}

export function secretsPath(envPath: string): string {
  return path.join(path.dirname(envPath), "backend.secrets");
}

function protectedValues(values: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(values).filter(([key, value]) => value && isProtectedKey(key)));
}

/** The decrypted values; {} when there is no file, null when it cannot be decrypted. */
export function readSecrets(envPath: string, cipher: SecretCipher): Record<string, string> | null {
  const file = secretsPath(envPath);
  if (!fs.existsSync(file)) return {};
  try {
    const values = JSON.parse(cipher.decrypt(fs.readFileSync(file))) as Record<string, string>;
    return typeof values === "object" && values !== null ? values : null;
  } catch {
    return null;
  }
}

/** Whether the encrypted keys, if there are any, can be opened now. */
export function keysAreReadable(envPath: string, cipher: SecretCipher): boolean {
  if (!fs.existsSync(secretsPath(envPath))) return true;
  return cipher.isAvailable() && readSecrets(envPath, cipher) !== null;
}

export function writeSecrets(envPath: string, values: Record<string, string>, cipher: SecretCipher): void {
  const file = secretsPath(envPath);
  const partial = `${file}.partial`;
  fs.writeFileSync(partial, cipher.encrypt(JSON.stringify(values)), { mode: 0o600 });
  // Only trust the file once it has been read back: the plain values are erased next.
  if (cipher.decrypt(fs.readFileSync(partial)) !== JSON.stringify(values)) {
    throw new Error("the encrypted keys could not be read back");
  }
  fs.renameSync(partial, file);
}

export type ProtectResult = "protected" | "unavailable" | "replaced";

/**
 * Moves keys from backend.env into the encrypted file. Safe to run on every start: a key
 * typed into backend.env by hand moves too.
 *
 * `replaced` means Windows could not decrypt the old file (another account, a copied
 * folder). The studio's own keys are made anew so it still starts; keys saved in Settings
 * and AI provider keys have to be entered again.
 */
export function protectSecrets(envPath: string, templatePath: string, cipher: SecretCipher): ProtectResult {
  if (!cipher.isAvailable()) return "unavailable";
  const plain = protectedValues(parseEnvText(fs.readFileSync(envPath, "utf-8")));
  let stored = readSecrets(envPath, cipher);
  const replaced = stored === null;
  if (stored === null) {
    fs.renameSync(secretsPath(envPath), `${secretsPath(envPath)}.locked-${Date.now()}`);
    stored = protectedValues(parseEnvText(renderEnv(fs.readFileSync(templatePath, "utf-8"), {})));
  }
  if (replaced || Object.keys(plain).length > 0) {
    writeSecrets(envPath, { ...stored, ...plain }, cipher);
    upsertEnvValues(envPath, Object.fromEntries(Object.keys(plain).map((key) => [key, ""])));
  }
  return replaced ? "replaced" : "protected";
}

/** Settings and keys together, for the embedded server and for `docker compose`. */
export function readBackendEnv(envPath: string, cipher: SecretCipher): Record<string, string> {
  if (!fs.existsSync(envPath)) return {};
  const settings = parseEnvText(fs.readFileSync(envPath, "utf-8"));
  const secrets = cipher.isAvailable() ? readSecrets(envPath, cipher) : null;
  return { ...settings, ...secrets, ...protectedValues(settings) };
}

/** Only the keys: `docker compose` reads the settings from backend.env itself. */
export function composeSecrets(envPath: string, cipher: SecretCipher): Record<string, string> {
  return protectedValues(readBackendEnv(envPath, cipher));
}
