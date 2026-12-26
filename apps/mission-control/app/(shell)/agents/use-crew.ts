import { useCallback, useState } from "react";

import { errorWords, getOperationsAgents } from "../../lib/api-client";
import type { LiveStateStreamEvent, OperationsAgentsSnapshot } from "../../lib/types";
import { useLiveStream } from "../../lib/use-live-stream";
import { useLoadData } from "../../lib/use-load-data";
import { crewLines, streamLine, type LogEntry } from "./crew-log";

const MAX_LOG_ENTRIES = 2500;

/** The crew as it is now, and what it reported since the page was opened. */
export function useCrew() {
  const [snapshot, setSnapshot] = useState<OperationsAgentsSnapshot | null>(null);
  const [log, setLog] = useState<LogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loadedAt, setLoadedAt] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const data = await getOperationsAgents();
      setSnapshot(data);
      setLoadedAt(new Date().toISOString());
      setLog((current) => [...crewLines(data), ...current].slice(0, MAX_LOG_ENTRIES));
    } catch (loadError) {
      setError(errorWords(loadError, "Unable to load agent telemetry."));
    } finally {
      setLoading(false);
    }
  }, []);

  useLoadData(load);

  const onEvent = useCallback((event: LiveStateStreamEvent) => {
    const line = streamLine(event);
    if (line) setLog((current) => [line, ...current].slice(0, MAX_LOG_ENTRIES));
    return line !== null;
  }, []);

  const stream = useLiveStream({ load, onEvent });

  return { snapshot, log, loading, error, loadedAt, stream };
}
