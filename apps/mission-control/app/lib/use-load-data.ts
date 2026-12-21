"use client";

import { useEffect, useEffectEvent } from "react";

/**
 * Runs `load` when the component mounts, again whenever `key` changes, and
 * every `intervalMs` milliseconds when an interval is given.
 *
 * This is the one place pages start API fetches from an effect. `load`
 * always sees the latest props and state (it is wrapped in an effect event),
 * so callers don't need to memoize it, and its state updates happen when the
 * request settles rather than synchronously inside the effect.
 */
export function useLoadData(
  load: () => Promise<unknown> | void,
  options: { intervalMs?: number; key?: unknown } = {},
): void {
  const { intervalMs, key } = options;
  const run = useEffectEvent(() => {
    void load();
  });

  useEffect(() => {
    run();
    if (!intervalMs) return undefined;
    const id = window.setInterval(run, intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs, key]);
}
