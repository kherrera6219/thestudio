/** The keys in a HashiCorp Vault, for a server (KV version 2). */

import { text } from "../config";
import { normalizeModel, normalizeProvider } from "./models";
import {
  DEFAULT_SLOT_TTL_SECONDS,
  addSeconds,
  isExpired,
  normalizeSlotId,
  resolveExpiresAt,
  resolveTtlSeconds,
  toSlotRecord,
  type VaultEntry,
  type VaultSlotRecord,
} from "./slots";

type CachedToken = {
  token: string;
  expiresAt: number;
};

let cachedVaultToken: CachedToken | null = null;

const VAULT_ADDR = text("VAULT_ADDR");
const VAULT_TOKEN = text("VAULT_TOKEN");
const VAULT_ROLE_ID = text("VAULT_ROLE_ID");
const VAULT_SECRET_ID = text("VAULT_SECRET_ID");
const VAULT_NAMESPACE = text("VAULT_NAMESPACE");
const VAULT_KV_MOUNT = text("VAULT_KV_MOUNT");
const VAULT_KV_PREFIX = text("VAULT_KV_PREFIX").replace(/^\/+|\/+$/g, "");
const TOKEN_RENEWAL_WINDOW_MS = 60_000;

/** Whether this backend is set up. */
export const hashicorpReady = (): boolean =>
  Boolean(VAULT_ADDR && (VAULT_TOKEN || (VAULT_ROLE_ID && VAULT_SECRET_ID)));

function vaultApiUrl(path: string): string {
  return `${VAULT_ADDR.replace(/\/+$/, "")}${path}`;
}

function vaultHeaders(token: string, includeJson = false): HeadersInit {
  const headers: Record<string, string> = {
    "X-Vault-Token": token,
  };
  if (VAULT_NAMESPACE) {
    headers["X-Vault-Namespace"] = VAULT_NAMESPACE;
  }
  if (includeJson) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

function vaultEntryDataPath(slotId: string): string {
  return `/v1/${VAULT_KV_MOUNT}/data/${VAULT_KV_PREFIX}/${encodeURIComponent(slotId)}`;
}

function vaultEntryMetadataPath(slotId: string): string {
  return `/v1/${VAULT_KV_MOUNT}/metadata/${VAULT_KV_PREFIX}/${encodeURIComponent(slotId)}`;
}

function vaultListMetadataPath(): string {
  return `/v1/${VAULT_KV_MOUNT}/metadata/${VAULT_KV_PREFIX}`;
}

async function vaultFetchJson<T>(path: string, init: RequestInit): Promise<T | null> {
  const response = await fetch(vaultApiUrl(path), {
    ...init,
    cache: "no-store",
  });
  if (response.status === 404) {
    return null;
  }
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Vault request failed with status ${response.status}.`);
  }
  const payload = (await response.json()) as T;
  return payload;
}

async function resolveVaultToken(): Promise<string> {
  if (VAULT_TOKEN) {
    return VAULT_TOKEN;
  }
  if (!cachedVaultToken || cachedVaultToken.expiresAt <= Date.now() + TOKEN_RENEWAL_WINDOW_MS) {
    cachedVaultToken = await logIn();
  }
  return cachedVaultToken.token;
}

async function logIn(): Promise<CachedToken> {
  if (!VAULT_ADDR || !VAULT_ROLE_ID || !VAULT_SECRET_ID) {
    throw new Error("Vault AppRole credentials are not configured.");
  }

  type VaultLoginResponse = {
    auth?: {
      client_token?: string;
      lease_duration?: number;
    };
  };

  const payload = await vaultFetchJson<VaultLoginResponse>("/v1/auth/approle/login", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(VAULT_NAMESPACE ? { "X-Vault-Namespace": VAULT_NAMESPACE } : {}) },
    body: JSON.stringify({
      role_id: VAULT_ROLE_ID,
      secret_id: VAULT_SECRET_ID,
    }),
  });
  const token = payload?.auth?.client_token?.trim() ?? "";
  if (!token) {
    throw new Error("Vault AppRole login did not return a client token.");
  }
  const leaseDurationSeconds = Number(payload?.auth?.lease_duration ?? 3600);
  return { token, expiresAt: Date.now() + Math.max(60, leaseDurationSeconds) * 1000 };
}

async function vaultReadEntry(slotId: string): Promise<VaultEntry | null> {
  const token = await resolveVaultToken();
  type VaultDataResponse = {
    data?: {
      data?: {
        provider?: string;
        model?: string;
        secret?: string;
        created_at?: string;
        updated_at?: string;
        expires_at?: string;
        ttl_seconds?: number;
      };
    };
  };

  const payload = await vaultFetchJson<VaultDataResponse>(vaultEntryDataPath(slotId), {
    method: "GET",
    headers: vaultHeaders(token),
  });
  const data = payload?.data?.data;
  if (!data?.secret) {
    return null;
  }
  const provider = normalizeProvider(String(data.provider ?? "operator"));
  return {
    slotId,
    provider,
    model: normalizeModel(data.model, provider),
    secret: String(data.secret),
    createdAt: String(data.created_at ?? data.updated_at ?? new Date().toISOString()),
    updatedAt: String(data.updated_at ?? new Date().toISOString()),
    expiresAt: resolveExpiresAt(String(data.updated_at ?? new Date().toISOString()), data.expires_at, data.ttl_seconds),
    ttlSeconds: resolveTtlSeconds(data.ttl_seconds),
  };
}

export async function vaultListVaultSlots(): Promise<VaultSlotRecord[]> {
  const token = await resolveVaultToken();
  type VaultListResponse = {
    data?: {
      keys?: string[];
    };
  };
  const payload = await vaultFetchJson<VaultListResponse>(vaultListMetadataPath(), {
    method: "LIST",
    headers: vaultHeaders(token),
  });
  const keys = Array.isArray(payload?.data?.keys) ? payload.data.keys : [];
  const records = await Promise.all(
    keys
      .map((item) => normalizeSlotId(String(item).replace(/\/+$/, "")))
      .filter((item) => item.length > 0)
      .map(async (slotId) => vaultReadEntry(slotId)),
  );
  return records
    .filter((item): item is VaultEntry => item !== null)
    .sort((left, right) => left.slotId.localeCompare(right.slotId))
    .map((item) => toSlotRecord(item, "hashicorp-vault"));
}

export async function vaultUpsertVaultSlot(
  slotId: string,
  provider: string,
  secret: string,
  model?: string,
): Promise<VaultSlotRecord> {
  const normalizedSlot = normalizeSlotId(slotId);
  const normalizedSecret = secret.trim();
  if (!normalizedSlot || !normalizedSecret) {
    throw new Error("slot_id and secret are required");
  }
  const updatedAt = new Date().toISOString();
  const ttlSeconds = DEFAULT_SLOT_TTL_SECONDS;
  const normalizedProvider = normalizeProvider(provider);
  const normalizedModel = normalizeModel(model, normalizedProvider);
  const token = await resolveVaultToken();
  await vaultFetchJson(vaultEntryDataPath(normalizedSlot), {
    method: "POST",
    headers: vaultHeaders(token, true),
    body: JSON.stringify({
      data: {
        slot_id: normalizedSlot,
        provider: normalizedProvider,
        model: normalizedModel,
        secret: normalizedSecret,
        created_at: updatedAt,
        updated_at: updatedAt,
        expires_at: addSeconds(updatedAt, ttlSeconds),
        ttl_seconds: ttlSeconds,
      },
    }),
  });
  return toSlotRecord(
    {
      slotId: normalizedSlot,
      provider: normalizedProvider,
      model: normalizedModel,
      secret: normalizedSecret,
      createdAt: updatedAt,
      updatedAt,
      expiresAt: addSeconds(updatedAt, ttlSeconds),
      ttlSeconds,
    },
    "hashicorp-vault",
  );
}

export async function vaultUpdateVaultSlotMetadata(
  slotId: string,
  provider: string,
  model?: string,
): Promise<VaultSlotRecord> {
  const normalizedSlot = normalizeSlotId(slotId);
  const existing = await vaultReadEntry(normalizedSlot);
  if (!existing || isExpired(existing)) {
    throw new Error("Vault slot does not exist.");
  }
  const normalizedProvider = normalizeProvider(provider);
  const normalizedModel = normalizeModel(model, normalizedProvider);
  const updatedAt = new Date().toISOString();
  const token = await resolveVaultToken();
  await vaultFetchJson(vaultEntryDataPath(normalizedSlot), {
    method: "POST",
    headers: vaultHeaders(token, true),
    body: JSON.stringify({
      data: {
        slot_id: normalizedSlot,
        provider: normalizedProvider,
        model: normalizedModel,
        secret: existing.secret,
        created_at: existing.createdAt,
        updated_at: updatedAt,
        expires_at: existing.expiresAt,
        ttl_seconds: existing.ttlSeconds,
      },
    }),
  });
  return toSlotRecord(
    {
      ...existing,
      provider: normalizedProvider,
      model: normalizedModel,
      updatedAt,
    },
    "hashicorp-vault",
  );
}

export async function vaultDeleteVaultSlot(slotId: string): Promise<boolean> {
  const token = await resolveVaultToken();
  const response = await fetch(vaultApiUrl(vaultEntryMetadataPath(normalizeSlotId(slotId))), {
    method: "DELETE",
    headers: vaultHeaders(token),
    cache: "no-store",
  });
  if (response.status === 404) {
    return false;
  }
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Vault delete failed with status ${response.status}.`);
  }
  return true;
}

export async function vaultGetVaultSecret(slotId: string): Promise<string | null> {
  const entry = await vaultReadEntry(normalizeSlotId(slotId));
  if (!entry || isExpired(entry)) {
    return null;
  }
  return entry.secret;
}
