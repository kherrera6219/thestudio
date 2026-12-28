import { useCallback, useEffect, useRef, useState } from "react";

import {
  errorWords,
  getStudioProduction,
  getStudioRunState,
  getStudioStatusSheet,
  listStudioAssets,
  listStudioTakes,
  type StudioAsset,
  type StudioAssetList,
  type StudioProductionDetail,
  type StudioRunState,
  type StudioStatusSheet,
} from "../../../lib/api-client";
import { useLoadData } from "../../../lib/use-load-data";
import { IDLE_POLL_MS, STEP_POLL_MS, useWatch } from "../../../lib/use-watch";

const RUN_POLL_MS = 5_000;
const FILES_STEP = 200;
// Somebody is waiting for it to stop.
const STOP_POLL_MS = 1_500;
// One slow step before or between the runs. Its page follows it; nothing is filmed yet.
const STEPS = new Set(["producer", "rights", "script", "storyboard", "shot", "picture", "repair", "language", "notes", "draft"]);

/** The slow step that runs now, unless it is a run of its own. */
export function stepOf(production: StudioProductionDetail | null): string | null {
  const kind = production?.running_job?.kind;
  return kind && STEPS.has(kind) ? kind : null;
}

function isWatched(production: StudioProductionDetail | null, run: StudioRunState | null): boolean {
  if (production?.status === "in_production" || run?.running === true) return true;
  return Boolean(production?.running_job) && !stepOf(production);
}

/** One production with its files and its run, kept up to date while anything happens to it. */
export function useProduction(productionId: string) {
  const [production, setProduction] = useState<StudioProductionDetail | null>(null);
  const [files, setFiles] = useState<StudioAssetList>({ assets: [], total: 0 });
  // How many files the list shows; a long film has thousands.
  const [filesShown, setFilesShown] = useState(FILES_STEP);
  const [takes, setTakes] = useState<StudioAsset[]>([]);
  const [sheet, setSheet] = useState<StudioStatusSheet | null>(null);
  const [run, setRun] = useState<StudioRunState | null>(null);
  // Null until there is a cap or the person types one, so that a reload never refills a field
  // they just emptied.
  const [cap, setCap] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Answers can overtake each other; an older one must not bring back what is over.
  const asked = useRef(0);
  const shown = useRef(0);
  const look = useCallback(async () => {
    const turn = ++asked.current;
    const detail = await getStudioProduction(productionId);
    if (turn > shown.current) {
      shown.current = turn;
      setProduction(detail);
    }
    return detail;
  }, [productionId]);

  const reload = useCallback(async () => {
    try {
      const [detail, made, clips, status] = await Promise.all([
        look(),
        listStudioAssets(productionId, filesShown).catch(() => null),
        listStudioTakes(productionId).catch(() => null),
        getStudioStatusSheet(productionId).catch(() => null),
      ]);
      // A list that failed to load keeps what is on screen, and so a shot that is playing.
      setFiles((current) => made ?? current);
      setTakes((current) => clips ?? current);
      setSheet((current) => status ?? current);
      setLoadError(null);
      setCap((current) => current ?? (detail.cost_cap_usd ? String(detail.cost_cap_usd) : null));
    } catch (error) {
      setLoadError(errorWords(error, "Unable to load the production."));
    }
  }, [productionId, filesShown, look]);

  useLoadData(reload, { key: `${productionId} ${filesShown}` });

  const watching = isWatched(production, run);
  const stopping = Boolean(production?.running_job?.stop_requested_at);
  useEffect(() => {
    if (!watching) {
      return;
    }
    let cancelled = false;
    const tick = async () => {
      try {
        const state = await getStudioRunState(productionId);
        if (cancelled) {
          return;
        }
        setRun(state);
        // While it runs too, so each shot can be watched as soon as it is filmed.
        await reload();
      } catch {
        // A missed poll is retried on the next tick.
      }
    };
    void tick();
    const timer = window.setInterval(() => void tick(), stopping ? STOP_POLL_MS : RUN_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [productionId, watching, stopping, reload]);

  const step = stepOf(production);
  // A slow step may have been started here, before a reload, or in another window.
  useWatch(
    async () => {
      try {
        const detail = await look();
        const over = step !== null && !detail.running_job;
        const changed = detail.updated_at !== production?.updated_at || detail.status !== production?.status;
        if (over || changed) {
          await reload();
        }
      } catch {
        // A missed look is made up for by the next one.
      }
    },
    step ? STEP_POLL_MS : IDLE_POLL_MS,
  );

  return {
    production,
    run,
    files,
    takes,
    sheet,
    cap: cap ?? "",
    setCap,
    loadError,
    reload,
    showMoreFiles: () => setFilesShown((count) => count + FILES_STEP),
    /** The run was just started, so it need not be asked for. */
    markRunning: () => setRun((current) => (current ? { ...current, running: true } : current)),
  };
}

export type ProductionState = ReturnType<typeof useProduction>;
