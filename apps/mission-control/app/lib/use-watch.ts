"use client";

import { useEffect, useEffectEvent } from "react";

/** How often a page looks again while the studio works on one slow step. */
export const STEP_POLL_MS = 1_500;
/** How often it looks when nothing runs, for what was started in another window. */
export const IDLE_POLL_MS = 15_000;

/** Runs `look` every `everyMs`, and at once when the person comes back to the window. */
export function useWatch(look: () => Promise<unknown>, everyMs: number): void {
  const run = useEffectEvent(() => {
    if (document.visibilityState !== "hidden") {
      void look();
    }
  });

  useEffect(() => {
    const id = window.setInterval(run, everyMs);
    window.addEventListener("focus", run);
    document.addEventListener("visibilitychange", run);
    return () => {
      window.clearInterval(id);
      window.removeEventListener("focus", run);
      document.removeEventListener("visibilitychange", run);
    };
  }, [everyMs]);
}
