import { useMemo, useState } from "react";

import { ApiError, errorWords, fetchJson, getOperationsAgentIntegrations } from "../../lib/api-client";
import type { OperationsAgentIntegrationsSnapshot } from "../../lib/types";
import { useLoadData } from "../../lib/use-load-data";
import { keyRows, type SavedKey } from "./key-rows";

type KeyList = { slots?: SavedKey[]; problem?: string | null };

/**
 * Whether the studio is away, and does not only refuse: a refusal comes from a studio that runs,
 * and must not hide the page.
 */
function isAway(reason: unknown): boolean {
  if (reason instanceof ApiError) return [502, 503, 504].includes(reason.statusCode);
  return (
    reason instanceof Error &&
    ["Failed to fetch", "NetworkError", "ECONNREFUSED"].some((words) => reason.message.includes(words))
  );
}

/** The saved keys, beside the roles that can have one. */
export function useKeys() {
  const [snapshot, setSnapshot] = useState<OperationsAgentIntegrationsSnapshot | null>(null);
  const [savedKeys, setSavedKeys] = useState<SavedKey[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);

  async function reload() {
    setLoadError(null);
    const keys = fetchJson<KeyList>("/api/vault", { method: "GET" })
      .then((answer) => {
        setSavedKeys(Array.isArray(answer.slots) ? answer.slots : []);
        setProblem(answer.problem ?? null);
      })
      .catch((reason: unknown) => setLoadError(errorWords(reason, "Unable to load the list of keys.")))
      .finally(() => setLoaded(true));
    const roles = getOperationsAgentIntegrations()
      .then((value) => {
        setSnapshot(value);
        setOffline(false);
      })
      .catch((reason: unknown) => {
        if (isAway(reason)) setOffline(true);
      });
    await Promise.allSettled([keys, roles]);
  }
  useLoadData(reload);

  const rows = useMemo(() => keyRows(snapshot, savedKeys, loaded), [snapshot, savedKeys, loaded]);
  const mainModel = savedKeys.find((saved) => saved.slot_id === "ACTIVE-LLM-ROUTE") ?? null;
  return { rows, mainModel, problem, loadError, offline, reload };
}
