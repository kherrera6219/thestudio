"use client";

import { useEffect, useState } from "react";

/**
 * Returns a human-readable time-since string that updates every 5 seconds.
 * Pass `null` when no data has been fetched yet.
 *
 * Examples: "just now", "12s ago", "3m ago", "1h ago"
 */
function formatAge(timestamp: string, now: number): string {
  const diff = Math.max(0, Math.floor((now - new Date(timestamp).getTime()) / 1000));
  if (diff < 10) return "just now";
  if (diff < 60) return `${diff}s ago`;
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  return `${Math.floor(diff / 3600)}h ago`;
}

export function useLastRefreshed(timestamp: string | null): string | null {
  // Clock tick, advanced every 5 seconds by the interval below; the label is
  // derived from it during render instead of being copied into state.
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!timestamp) return undefined;
    const id = window.setInterval(() => setNow(Date.now()), 5000);
    return () => window.clearInterval(id);
  }, [timestamp]);

  if (!timestamp) return null;
  // A timestamp newer than the last tick reads as "just now" until the next one.
  return formatAge(timestamp, Math.max(now, new Date(timestamp).getTime()));
}
