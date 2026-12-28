import { NextResponse } from "next/server";

import { isAuthorizedVaultRequest } from "./auth";
import { logged, NOT_LOGGED } from "../../lib/server/key-log";
import { traced } from "../../lib/server/log";
import { parseJsonObject, readTrimmedString } from "../../lib/server/request-validation";
import {
  deleteVaultSlot,
  listVaultSlots,
  updateVaultSlotMetadata,
  upsertVaultSlot,
  vaultProblem,
} from "../../lib/server/vault";

export const runtime = "nodejs";

function unauthorizedVaultResponse(): NextResponse {
  return NextResponse.json({ detail: "Vault authentication required." }, { status: 401 });
}

/** The slot as it is now: whether a key is added or replaced, and what is deleted. */
async function savedSlot(slotId: string) {
  return (await listVaultSlots()).find((slot) => slot.slot_id === slotId.toUpperCase());
}

async function list(request: Request) {
  if (!isAuthorizedVaultRequest(request)) {
    return unauthorizedVaultResponse();
  }
  return NextResponse.json({ slots: await listVaultSlots(), problem: await vaultProblem() });
}

async function save(request: Request) {
  if (!isAuthorizedVaultRequest(request)) {
    return unauthorizedVaultResponse();
  }
  try {
    const payload = await parseJsonObject(request);
    if (!payload) {
      return NextResponse.json({ detail: "Invalid JSON payload." }, { status: 400 });
    }
    const slotId = readTrimmedString(payload, "slot_id");
    const provider = readTrimmedString(payload, "provider");
    const model = readTrimmedString(payload, "model");
    const secret = readTrimmedString(payload, "secret");
    if (!slotId || !provider || !secret) {
      return NextResponse.json(
        { detail: "slot_id, provider, and secret are required." },
        { status: 400 },
      );
    }
    const change = (await savedSlot(slotId)) ? "replace" : "add";
    const saved = await logged({ slot_id: slotId, provider, model, change }, () =>
      upsertVaultSlot(slotId, provider, secret, model),
    );
    return NextResponse.json({ slot: saved });
  } catch (error) {
    return NextResponse.json(
      { detail: error instanceof Error ? error.message : "Unable to write vault record." },
      { status: 400 },
    );
  }
}

async function change(request: Request) {
  if (!isAuthorizedVaultRequest(request)) {
    return unauthorizedVaultResponse();
  }
  try {
    const payload = await parseJsonObject(request);
    if (!payload) {
      return NextResponse.json({ detail: "Invalid JSON payload." }, { status: 400 });
    }
    const slotId = readTrimmedString(payload, "slot_id");
    const provider = readTrimmedString(payload, "provider");
    const model = readTrimmedString(payload, "model");
    if (!slotId || !provider) {
      return NextResponse.json(
        { detail: "slot_id and provider are required." },
        { status: 400 },
      );
    }
    const saved = await logged({ slot_id: slotId, provider, model, change: "choose_model" }, () =>
      updateVaultSlotMetadata(slotId, provider, model),
    );
    return NextResponse.json({ slot: saved });
  } catch (error) {
    return NextResponse.json(
      { detail: error instanceof Error ? error.message : "Unable to update vault metadata." },
      { status: 400 },
    );
  }
}

async function remove(request: Request) {
  if (!isAuthorizedVaultRequest(request)) {
    return unauthorizedVaultResponse();
  }
  try {
    const payload = await parseJsonObject(request);
    if (!payload) {
      return NextResponse.json({ detail: "Invalid JSON payload." }, { status: 400 });
    }
    const slotId = readTrimmedString(payload, "slot_id");
    if (!slotId) {
      return NextResponse.json({ detail: "slot_id is required." }, { status: 400 });
    }
    const slot = await savedSlot(slotId);
    if (!slot) {
      return NextResponse.json({ removed: false });
    }
    const removed = await logged(
      { slot_id: slotId, provider: slot.provider, model: slot.model ?? "", change: "delete" },
      () => deleteVaultSlot(slotId),
    );
    return NextResponse.json({ removed });
  } catch (error) {
    const detail =
      error instanceof Error && error.message === NOT_LOGGED ? NOT_LOGGED : "Unable to delete vault record.";
    return NextResponse.json({ detail }, { status: 400 });
  }
}

export const GET = traced(list);
export const POST = traced(save);
export const PATCH = traced(change);
export const DELETE = traced(remove);
