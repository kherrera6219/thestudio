/**
 * Brings the settings of an installed studio up to date with a new version of the app.
 *
 * `backend.env` is the person's file. Only this changes in it:
 *
 * - a setting that the new version added gets its default (a new password is left to
 *   service-passwords.ts, which makes a random one);
 * - a setting that nothing reads any more is taken out, here and in `backend.secrets`;
 * - ENVIRONMENT becomes `desktop` when it said `development`, nothing, or something that is
 *   no environment, which the services would take for production.
 *
 * Every other line stays byte for byte. The files as they were are kept beside the new ones
 * first, and each file is replaced in one step, so it does not matter when the PC is switched
 * off: the next start finds the old file or the new one, and goes on from there.
 */
import fs from "fs";

import { RETIRED_NAMES, environmentOf } from "../app/lib/settings-check";
import { writeEnvFile } from "./env-generator";
import { parseEnvText } from "./factory-stack";
import { isProtectedKey, keysAreReadable, readSecrets, secretsPath, writeSecrets, type SecretCipher } from "./secrets";

export type SettingsUpgrade = { added: string[]; removed: string[]; environment: boolean };

const retired = new Set(RETIRED_NAMES);
const nameOf = (line: string) => (/^\s*#/.test(line) ? "" : line.split("=", 1)[0].trim());

/** Keeps a file as it was before this version. A copy that is there already is older. */
function keepCopy(file: string, version: string): void {
  const copy = `${file}.before-${version}`;
  if (fs.existsSync(copy)) return;
  const partial = `${copy}.partial`;
  fs.writeFileSync(partial, fs.readFileSync(file), { mode: 0o600, flush: true });
  fs.renameSync(partial, copy);
}

/** Whether an environment's name has no place in the installed app. */
function belongsToAnother(environment: string | undefined): boolean {
  const name = (environment ?? "").trim().toLowerCase();
  if (environmentOf(name) === "development") return true;
  // A name nobody knows counts as production there, and could lock the person out.
  return environmentOf(name) === "production" && name !== "production" && name !== "prod";
}

export function upgradeSettings(options: {
  envPath: string;
  templatePath: string;
  cipher: SecretCipher;
  version: string;
}): SettingsUpgrade {
  const { envPath, cipher, version } = options;
  const original = fs.readFileSync(envPath, "utf-8");
  const template = parseEnvText(fs.readFileSync(options.templatePath, "utf-8"));
  const current = parseEnvText(original);

  const stored = keysAreReadable(envPath, cipher) ? readSecretsOrNone(envPath, cipher) : {};
  const oldSecrets = Object.keys(stored).filter((name) => retired.has(name));
  const removed = [...new Set([...Object.keys(current).filter((name) => retired.has(name)), ...oldSecrets])];
  const environment = belongsToAnother(current.ENVIRONMENT);
  const added = Object.keys(template).filter(
    (name) =>
      !(name in current) &&
      name !== "ENVIRONMENT" &&
      !/CHANGE_?ME/i.test(template[name]) &&
      // A key that has its place in backend.secrets is not missing here.
      !(isProtectedKey(name) && name in stored),
  );
  if (added.length + removed.length === 0 && !environment) return { added, removed, environment };

  keepCopy(envPath, version);
  if (oldSecrets.length > 0) {
    keepCopy(secretsPath(envPath), version);
    writeSecrets(envPath, Object.fromEntries(Object.entries(stored).filter(([name]) => !retired.has(name))), cipher);
  }

  const newline = original.includes("\r\n") ? "\r\n" : "\n";
  const lines = original
    .split(/\r?\n/)
    .filter((line) => !retired.has(nameOf(line)))
    .map((line) => (environment && nameOf(line) === "ENVIRONMENT" ? "ENVIRONMENT=desktop" : line));
  while (lines.at(-1) === "") lines.pop();
  if (environment && !("ENVIRONMENT" in current)) lines.push("ENVIRONMENT=desktop");
  if (added.length > 0) {
    lines.push("", `# New in version ${version}. docs/SETTINGS_REFERENCE.md explains them.`);
    lines.push(...added.map((name) => `${name}=${template[name]}`));
  }
  writeEnvFile(envPath, lines.join(newline) + newline);
  return { added, removed, environment };
}

function readSecretsOrNone(envPath: string, cipher: SecretCipher): Record<string, string> {
  return cipher.isAvailable() ? (readSecrets(envPath, cipher) ?? {}) : {};
}
