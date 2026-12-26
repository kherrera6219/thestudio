/** Without an admin key: the keys are kept until the console stops, and never written. */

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

const vaultMemory = new Map<string, VaultEntry>();

export function memoryListVaultSlots(): VaultSlotRecord[] {
  return Array.from(vaultMemory.values())
    .sort((left, right) => left.slotId.localeCompare(right.slotId))
    .map((item) => toSlotRecord(item, "memory"));
}

export function memoryUpsertVaultSlot(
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
  const normalizedProvider = normalizeProvider(provider);
  const entry: VaultEntry = {
    slotId: normalizedSlot,
    provider: normalizedProvider,
    model: normalizeModel(model, normalizedProvider),
    secret: normalizedSecret,
    createdAt: updatedAt,
    updatedAt,
    expiresAt: addSeconds(updatedAt, ttlSeconds),
    ttlSeconds,
  };
  vaultMemory.set(normalizedSlot, entry);
  return toSlotRecord(entry, "memory");
}

export function memoryUpdateVaultSlotMetadata(
  slotId: string,
  provider: string,
  model?: string,
): VaultSlotRecord {
  const normalizedSlot = normalizeSlotId(slotId);
  const existing = vaultMemory.get(normalizedSlot);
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
  vaultMemory.set(normalizedSlot, entry);
  return toSlotRecord(entry, "memory");
}

export function memoryDeleteVaultSlot(slotId: string): boolean {
  return vaultMemory.delete(normalizeSlotId(slotId));
}

export function memoryGetVaultSecret(slotId: string): string | null {
  const entry = vaultMemory.get(normalizeSlotId(slotId));
  if (!entry || isExpired(entry)) {
    return null;
  }
  return entry.secret;
}
