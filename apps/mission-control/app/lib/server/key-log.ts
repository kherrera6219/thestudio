import "server-only";

import { gatewayFetch } from "./gateway-fetch";

/** What happens to a saved key. The key itself is never sent to the log. */
export type KeyChange = {
  slot_id: string;
  provider: string;
  model: string;
  change: "add" | "replace" | "delete" | "choose_model";
};

export const NOT_LOGGED =
  "Nothing was changed. The studio could not note this change in its activity log, so it did not make it. Start the studio's services, then try again.";

async function note(change: KeyChange, stage: "started" | "finished" | "failed"): Promise<void> {
  const base = (process.env.MISSION_API_BASE_URL ?? "").trim() || "http://127.0.0.1:8200";
  const key = (process.env.INTERNAL_SERVICE_API_KEY || process.env.ORCHESTRATOR_ADMIN_API_KEY || "").trim();
  const response = await gatewayFetch(new URL("/v1/audit/key-changes", base).toString(), {
    method: "POST",
    headers: new Headers({ "Content-Type": "application/json", "x-api-key": key }),
    body: new TextEncoder().encode(JSON.stringify({ ...change, stage })).buffer as ArrayBuffer,
    signal: AbortSignal.timeout(5_000),
  });
  if (!response.ok) throw new Error(`the activity log answered ${response.status}`);
}

/**
 * Change a saved key with an entry in the activity log before it and one for how it ended.
 * Without the first entry the key stays as it is. The keys are in a file, not in the
 * database, so a crash between the two leaves a "started" without an end.
 */
export async function logged<T>(change: KeyChange, make: () => Promise<T>): Promise<T> {
  try {
    await note(change, "started");
  } catch (error) {
    console.error("A key change was refused, because it could not be logged:", error);
    throw new Error(NOT_LOGGED);
  }
  let ended: "finished" | "failed" = "failed";
  try {
    const result = await make();
    ended = "finished";
    return result;
  } finally {
    await note(change, ended).catch((error: unknown) => {
      console.error(`The activity log does not say that a key change ${ended}:`, error);
    });
  }
}
