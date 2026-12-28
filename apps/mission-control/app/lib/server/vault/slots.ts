/** A saved key and the record of it that the screens get, never with the key itself. */

import { flag, number } from "../config";
import type { VaultModel, VaultProvider } from "./models";

export type VaultBackend = "memory" | "local-encrypted" | "hashicorp-vault";

export type VaultEntry = {
  slotId: string;
  provider: VaultProvider;
  model?: VaultModel;
  secret: string;
  createdAt: string;
  updatedAt: string;
  expiresAt: string;
  ttlSeconds: number;
};

export type VaultSlotRecord = {
  slot_id: string;
  provider: VaultProvider;
  model?: VaultModel;
  status: "set" | "expiring" | "expired" | "missing";
  last_rotated_at: string | null;
  masked_preview: string | null;
  expires_at: string | null;
  ttl_seconds: number | null;
  rotation_due: boolean;
  backend?: VaultBackend;
};

export const DEFAULT_SLOT_TTL_SECONDS = Math.max(
  3600,
  number("VAULT_SLOT_TTL_SECONDS") || number("VAULT_SLOT_TTL_DAYS") * 86400,
);
const ROTATION_WARNING_SECONDS = Math.max(
  3600,
  number("VAULT_SLOT_ROTATION_WARNING_SECONDS") || number("VAULT_SLOT_ROTATION_WARNING_DAYS") * 86400,
);
// Off by default: a key's age is a reason to change it, not a sign that the provider
// stopped accepting it.
const ENFORCE_SLOT_TTL = flag("VAULT_ENFORCE_SLOT_TTL");

export function normalizeSlotId(slotId: string): string {
  return slotId.trim().toUpperCase();
}

export function maskSecret(secret: string): string {
  const trimmed = secret.trim();
  if (trimmed.length <= 4) {
    return "****";
  }
  return `${trimmed.slice(0, 4)}${"*".repeat(Math.max(4, trimmed.length - 4))}`;
}

export function addSeconds(timestamp: string, seconds: number): string {
  const base = new Date(timestamp);
  return new Date(base.getTime() + seconds * 1000).toISOString();
}

export function resolveTtlSeconds(value: unknown): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) {
    return DEFAULT_SLOT_TTL_SECONDS;
  }
  return Math.max(3600, Math.floor(parsed));
}

export function resolveExpiresAt(updatedAt: string, expiresAt?: unknown, ttlSeconds?: unknown): string {
  if (typeof expiresAt === "string" && expiresAt.trim().length > 0) {
    return expiresAt;
  }
  return addSeconds(updatedAt, resolveTtlSeconds(ttlSeconds));
}

export function isExpired(entry: VaultEntry): boolean {
  return ENFORCE_SLOT_TTL && Date.parse(entry.expiresAt) <= Date.now();
}

function isRotationDue(entry: VaultEntry): boolean {
  return Date.parse(entry.expiresAt) <= Date.now() + ROTATION_WARNING_SECONDS * 1000;
}

export function toSlotRecord(entry: VaultEntry, backend: VaultBackend): VaultSlotRecord {
  const expired = isExpired(entry);
  const rotationDue = isRotationDue(entry);
  const status: VaultSlotRecord["status"] = expired
    ? "expired"
    : rotationDue
      ? "expiring"
      : "set";

  return {
    slot_id: entry.slotId,
    provider: entry.provider,
    model: entry.model,
    status,
    last_rotated_at: entry.updatedAt,
    masked_preview: maskSecret(entry.secret),
    expires_at: entry.expiresAt,
    ttl_seconds: entry.ttlSeconds,
    rotation_due: rotationDue,
    backend,
  };
}
