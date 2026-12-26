"use client";

import { useEffect, useRef, useState } from "react";

import { listStudioProductions, type ProductionFilters, type ProductionPage } from "./api-client";
import { useLoadData } from "./use-load-data";

const PAGE = 50;
const TYPING_MS = 250;
const NONE: ProductionPage = { productions: [], total: 0, status_counts: {}, next_cursor: null };

/** `value`, once it has not changed for a moment, so that a search does not ask for each letter. */
export function useSettled(value: string, ms = TYPING_MS): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setSettled(value), ms);
    return () => window.clearTimeout(id);
  }, [value, ms]);
  return settled;
}

/**
 * A list of productions that grows by a page at a time. Loading again keeps as many as are
 * shown, so a list the person scrolled through does not jump back to its first page.
 */
export function useProductions(filters: ProductionFilters, options: { intervalMs?: number } = {}) {
  const query = useSettled(filters.query ?? "");
  const wanted = { ...filters, query };
  const key = JSON.stringify([wanted.status ?? "", query, wanted.trash ?? false]);
  const [page, setPage] = useState<ProductionPage>(NONE);
  const [shownKey, setShownKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // An answer for filters that changed since must not replace the newer list.
  const latest = useRef(0);

  async function read(atLeast: number) {
    const mine = ++latest.current;
    setBusy(true);
    try {
      let list = await listStudioProductions({ ...wanted, limit: PAGE });
      while (list.next_cursor && list.productions.length < atLeast) {
        const next = await listStudioProductions({ ...wanted, limit: PAGE, cursor: list.next_cursor });
        list = { ...next, productions: [...list.productions, ...next.productions] };
      }
      if (mine !== latest.current) return;
      setPage(list);
      setShownKey(key);
      setError(null);
    } catch (problem) {
      if (mine !== latest.current) return;
      setError(problem instanceof Error ? problem.message : "Unable to load productions.");
    } finally {
      if (mine === latest.current) setBusy(false);
    }
  }

  const shown = shownKey === key ? page.productions.length : 0;
  const reload = () => read(shown);
  useLoadData(reload, { key, intervalMs: options.intervalMs });

  return {
    ...page,
    /** Nothing has come yet for these filters. */
    loading: shownKey !== key && error === null,
    busy,
    error,
    reload,
    more: () => read(shown + PAGE),
  };
}
