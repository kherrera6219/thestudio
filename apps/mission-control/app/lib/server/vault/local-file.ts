/**
 * The keys in one file on this computer, locked with MISSION_CONTROL_ADMIN_KEY
 * (AES-256-GCM). Installs keep this file through every upgrade: its shape must stay readable.
 */

import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";
import { chmodSync, copyFileSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";

import { text } from "../config";
import { normalizeModel, normalizeProvider } from "./models";
import {
  DEFAULT_SLOT_TTL_SECONDS,
  addSeconds,
  isExpired,
  normalizeSlotId,
  toSlotRecord,
  type VaultEntry,
  type VaultSlotRecord,
} from "./slots";

type EncryptedBlob = {
  iv: string;
  authTag: string;
  ciphertext: string;
};

type VaultFileEntry = Omit<VaultEntry, "secret"> & { secret: EncryptedBlob };

type VaultFileData = {
  version: number;
  entries: Record<string, VaultFileEntry>;
};

// Local encrypted file cache — loaded once on first access
let localVaultMemory: Map<string, VaultEntry> | null = null;
/** Why saved keys are missing, for the Settings page. */
let localVaultProblem: string | null = null;

const VAULT_ENCRYPTION_KEY = text("MISSION_CONTROL_ADMIN_KEY");
const CUSTOM_VAULT_FILE = text("VAULT_DATA_PATH");
const VAULT_DATA_FILE =
  CUSTOM_VAULT_FILE || join(/* turbopackIgnore: true */ homedir(), ".thestudio", "vault.json");
// Earlier versions shared this file with theFactory. It is read once to carry the
// studio's keys over, and never written.
const LEGACY_VAULT_FILE = CUSTOM_VAULT_FILE
  ? ""
  : join(/* turbopackIgnore: true */ homedir(), ".thefactory", "vault.json");

function isValidEncryptionKey(key: string): boolean {
  // Must be exactly 64 hex chars (32 bytes for AES-256)
  return /^[0-9a-f]{64}$/i.test(key);
}

/** Whether this backend can be used: it needs an admin key of the right form. */
export const localVaultReady = (): boolean => isValidEncryptionKey(VAULT_ENCRYPTION_KEY);

function encryptSecret(plaintext: string, keyHex: string): EncryptedBlob {
  const key = Buffer.from(keyHex, "hex"); // 32 bytes
  const iv = randomBytes(12); // 96-bit IV — GCM recommended size
  const cipher = createCipheriv("aes-256-gcm", key, iv);
  const ciphertext = Buffer.concat([cipher.update(plaintext, "utf8"), cipher.final()]);
  return {
    iv: iv.toString("hex"),
    authTag: cipher.getAuthTag().toString("hex"),
    ciphertext: ciphertext.toString("hex"),
  };
}

function decryptSecret(blob: EncryptedBlob, keyHex: string): string {
  const key = Buffer.from(keyHex, "hex");
  const decipher = createDecipheriv("aes-256-gcm", key, Buffer.from(blob.iv, "hex"));
  decipher.setAuthTag(Buffer.from(blob.authTag, "hex"));
  const plaintext = Buffer.concat([
    decipher.update(Buffer.from(blob.ciphertext, "hex")),
    decipher.final(),
  ]);
  return plaintext.toString("utf8");
}

/** The entries as stored, still encrypted; null when the file cannot be read as a vault. */
function storedEntries(file: string): Record<string, VaultFileEntry> | null {
  try {
    const data = JSON.parse(readFileSync(/* turbopackIgnore: true */ file, "utf8")) as VaultFileData | null;
    const entries = data?.entries ?? {};
    return typeof entries === "object" && !Array.isArray(entries) ? entries : null;
  } catch {
    return null;
  }
}

function opensWithOurKey(entry: VaultFileEntry): boolean {
  try {
    decryptSecret(entry.secret, VAULT_ENCRYPTION_KEY);
    return true;
  } catch {
    return false;
  }
}

/**
 * Entries this server cannot open, which a write must keep: they belong to another
 * MISSION_CONTROL_ADMIN_KEY and open again when that key is back. A damaged file is
 * copied aside first.
 */
function entriesToKeep(): Record<string, VaultFileEntry> {
  if (!existsSync(/* turbopackIgnore: true */ VAULT_DATA_FILE)) return {};
  const stored = storedEntries(VAULT_DATA_FILE);
  if (stored === null) {
    copyFileSync(/* turbopackIgnore: true */ VAULT_DATA_FILE, `${VAULT_DATA_FILE}.damaged-${Date.now()}`);
    return {};
  }
  return Object.fromEntries(Object.entries(stored).filter(([, entry]) => !opensWithOurKey(entry)));
}

function readLocalVaultFile(): Map<string, VaultEntry> {
  const map = new Map<string, VaultEntry>();
  try {
    const file = [VAULT_DATA_FILE, LEGACY_VAULT_FILE].find(
      (path) => path && existsSync(/* turbopackIgnore: true */ path),
    );
    if (!file) return map;
    const stored = storedEntries(file);
    if (stored === null) {
      console.error(`The saved keys in ${file} cannot be read: the file is damaged.`);
      localVaultProblem =
        "The file with your saved keys is damaged, so the studio cannot use them. Enter your keys again. The damaged file is kept beside the new one.";
      return map;
    }
    let otherKey = 0;
    for (const [slotId, entry] of Object.entries(stored)) {
      try {
        const secret = decryptSecret(entry.secret, VAULT_ENCRYPTION_KEY);
        const provider = normalizeProvider(String(entry.provider ?? "operator"));
        const model = normalizeModel(entry.model, provider);
        map.set(slotId, { ...entry, provider, model, secret });
      } catch {
        // Entry encrypted with a different key: not usable here, but kept on write.
        otherKey += 1;
      }
    }
    if (otherKey > 0) {
      console.error(`${otherKey} saved keys in ${file} were locked with another MISSION_CONTROL_ADMIN_KEY.`);
      localVaultProblem = `${otherKey === 1 ? "1 saved key was" : `${otherKey} saved keys were`} locked with another admin key, so the studio cannot open ${otherKey === 1 ? "it" : "them"}. Enter ${otherKey === 1 ? "that key" : "those keys"} again, or bring back the old MISSION_CONTROL_ADMIN_KEY.`;
    }
  } catch (error) {
    console.error("The saved keys cannot be read:", error);
    localVaultProblem = "The file with your saved keys cannot be read. The studio's log has the reason.";
  }
  return map;
}

function writeLocalVaultFile(memory: Map<string, VaultEntry>): void {
  const entries: Record<string, VaultFileEntry> = entriesToKeep();
  for (const [slotId, entry] of memory) {
    entries[slotId] = { ...entry, secret: encryptSecret(entry.secret, VAULT_ENCRYPTION_KEY) };
  }
  const dir = dirname(/* turbopackIgnore: true */ VAULT_DATA_FILE);
  if (!existsSync(/* turbopackIgnore: true */ dir)) {
    mkdirSync(/* turbopackIgnore: true */ dir, { recursive: true, mode: 0o700 });
  }
  // Written beside it and swapped in: a crash or a full disk leaves the old file whole.
  const partial = `${VAULT_DATA_FILE}.partial`;
  writeFileSync(
    /* turbopackIgnore: true */ partial,
    JSON.stringify({ version: 1, entries }, null, 2),
    { encoding: "utf8", mode: 0o600 },
  );
  if (process.platform !== "win32") {
    try {
      chmodSync(/* turbopackIgnore: true */ partial, 0o600);
    } catch {
      // Best-effort permission tightening on non-POSIX filesystems.
    }
  }
  renameSync(/* turbopackIgnore: true */ partial, /* turbopackIgnore: true */ VAULT_DATA_FILE);
}

/** Saves a changed copy first and uses it after, so the console never shows a key the file lacks. */
function changeLocalVault(change: (memory: Map<string, VaultEntry>) => void): void {
  const next = new Map(getLocalVaultMemory());
  change(next);
  writeLocalVaultFile(next);
  localVaultMemory = next;
  localVaultProblem = null;
}

function getLocalVaultMemory(): Map<string, VaultEntry> {
  if (localVaultMemory === null) {
    localVaultMemory = readLocalVaultFile();
  }
  return localVaultMemory;
}

export function localListVaultSlots(): VaultSlotRecord[] {
  return Array.from(getLocalVaultMemory().values())
    .sort((a, b) => a.slotId.localeCompare(b.slotId))
    .map((item) => toSlotRecord(item, "local-encrypted"));
}

export function localUpsertVaultSlot(
  slotId: string,
  provider: string,
  secret: string,
  model?: string,
): VaultSlotRecord {
  const normalizedSlot = normalizeSlotId(slotId);
  const normalizedSecret = secret.trim();
  if (!normalizedSlot || !normalizedSecret) {
    throw new Error("slot_id and secret are required");
  }
  const updatedAt = new Date().toISOString();
  const ttlSeconds = DEFAULT_SLOT_TTL_SECONDS;
  const existing = getLocalVaultMemory().get(normalizedSlot);
  const normalizedProvider = normalizeProvider(provider);
  const entry: VaultEntry = {
    slotId: normalizedSlot,
    provider: normalizedProvider,
    model: normalizeModel(model, normalizedProvider),
    secret: normalizedSecret,
    createdAt: existing?.createdAt ?? updatedAt,
    updatedAt,
    expiresAt: addSeconds(updatedAt, ttlSeconds),
    ttlSeconds,
  };
  changeLocalVault((memory) => memory.set(normalizedSlot, entry));
  return toSlotRecord(entry, "local-encrypted");
}

export function localUpdateVaultSlotMetadata(
  slotId: string,
  provider: string,
  model?: string,
): VaultSlotRecord {
  const normalizedSlot = normalizeSlotId(slotId);
  const existing = getLocalVaultMemory().get(normalizedSlot);
  if (!existing || isExpired(existing)) {
    throw new Error("Vault slot does not exist.");
  }
  const normalizedProvider = normalizeProvider(provider);
  const entry: VaultEntry = {
    ...existing,
    provider: normalizedProvider,
    model: normalizeModel(model, normalizedProvider),
    updatedAt: new Date().toISOString(),
  };
  changeLocalVault((memory) => memory.set(normalizedSlot, entry));
  return toSlotRecord(entry, "local-encrypted");
}

export function localDeleteVaultSlot(slotId: string): boolean {
  const normalizedSlot = normalizeSlotId(slotId);
  if (!getLocalVaultMemory().has(normalizedSlot)) return false;
  changeLocalVault((memory) => memory.delete(normalizedSlot));
  return true;
}

export function localGetVaultSecret(slotId: string): string | null {
  const entry = getLocalVaultMemory().get(normalizeSlotId(slotId));
  if (!entry || isExpired(entry)) return null;
  return entry.secret;
}

export function localProblem(): string | null {
  getLocalVaultMemory();
  return localVaultProblem;
}
