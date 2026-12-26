import { useState } from "react";

import {
  errorWords,
  listOperationsAlerts,
  listOperationsEvents,
  listStudioProductions,
} from "../../lib/api-client";
import { useLoadData } from "../../lib/use-load-data";
import { alertToEntry, eventToEntry, inOrder, productionToEntry, type AuditEntry } from "./entries";

const CHANGES = 100;

/** Where the productions and changes that are not loaded yet start. */
type Older = { films: string | null; events: string | null };

/** The first page of everything, or what comes after `from`. */
async function ask(from?: Older) {
  const answers = await Promise.allSettled([
    from && !from.films ? null : listStudioProductions({ limit: CHANGES, cursor: from?.films }),
    from ? [] : listOperationsAlerts(50),
    from && !from.events ? [] : listOperationsEvents(CHANGES, from?.events ?? undefined),
  ]);
  const missing = ["productions", "alerts", "production changes"].filter(
    (_, index) => answers[index].status === "rejected",
  );
  const [films, alerts, events] = answers.map((answer) =>
    answer.status === "fulfilled" ? answer.value : null,
  ) as [
    Awaited<ReturnType<typeof listStudioProductions>> | null,
    Awaited<ReturnType<typeof listOperationsAlerts>> | null,
    Awaited<ReturnType<typeof listOperationsEvents>> | null,
  ];
  return { films, alerts: alerts ?? [], events: events ?? [], missing };
}

function entriesOf({ films, alerts, events }: Awaited<ReturnType<typeof ask>>): AuditEntry[] {
  const productions = films?.productions ?? [];
  const titles = new Map(productions.map((film) => [film.production_id, film.title]));
  return [
    ...productions.map(productionToEntry),
    ...alerts.map(alertToEntry),
    ...events.map((event) => eventToEntry(event, titles)),
  ];
}

/** Everything that happened, page by page, and what could not be loaded. */
export function useActivity(onFresh: () => void) {
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [older, setOlder] = useState<Older>({ films: null, events: null });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState<string[]>([]);
  const [loadedAt, setLoadedAt] = useState<string | null>(null);

  async function load(from?: Older) {
    setLoading(true);
    setError(null);
    try {
      const answer = await ask(from);
      const found = entriesOf(answer);
      const last = answer.events.length === CHANGES ? answer.events.at(-1) : undefined;
      setMissing(answer.missing);
      setOlder({ films: answer.films?.next_cursor ?? null, events: last?.cursor ?? null });
      setEntries((shown) => inOrder(from ? [...shown, ...found] : found));
      if (answer.missing.length === 3) {
        setError("Nothing could be loaded. Start the studio, then choose Refresh.");
      }
      if (!from) {
        setLoadedAt(new Date().toISOString());
        onFresh();
      }
    } catch (reason) {
      setError(errorWords(reason, "Unable to load the activity log."));
    } finally {
      setLoading(false);
    }
  }
  useLoadData(() => load());

  return {
    entries,
    loading,
    error,
    missing,
    loadedAt,
    hasOlder: Boolean(older.films ?? older.events),
    refresh: () => void load(),
    loadOlder: () => void load(older),
  };
}
