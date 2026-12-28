import { useEffect, useRef, useState } from "react";

import { missionStateStreamUrl, parseLiveStateStreamMessage } from "./api-client";
import type { LiveStateStreamEvent } from "./types";

const POLL_INTERVAL_MS = 2000;
const REFRESH_DEBOUNCE_MS = 500;

/**
 * What the studio reports while it happens. Without a stream the page asks every two seconds.
 *
 * `onEvent` says whether it used the event; then `load` runs too, at most twice a second, so
 * that the page never drifts from what the studio has stored. All three must be stable.
 */
export function useLiveStream({
  load,
  onEvent,
  onOpen,
  paused = false,
}: {
  load: () => Promise<void>;
  onEvent: (event: LiveStateStreamEvent) => boolean;
  onOpen?: () => void;
  paused?: boolean;
}) {
  const [transportMode, setTransportMode] = useState<"stream" | "poll">("poll");
  const [eventsSeen, setEventsSeen] = useState(0);
  const [errors, setErrors] = useState(0);
  const [polls, setPolls] = useState(0);
  const lastRefreshRef = useRef(0);

  useEffect(() => {
    // While paused the transport mode is left as it was; resuming sets it again below.
    if (paused) {
      return;
    }

    const startPollingFallback = () => {
      setTransportMode("poll");
      void load();
      const intervalId = window.setInterval(() => {
        setPolls((count) => count + 1);
        void load();
      }, POLL_INTERVAL_MS);
      return () => window.clearInterval(intervalId);
    };

    if (typeof window === "undefined" || typeof window.EventSource === "undefined") {
      return startPollingFallback();
    }

    const eventSource = new EventSource(missionStateStreamUrl({ includeAgentEvents: true }));
    let closeFallback: (() => void) | null = null;
    let streamOpen = false;

    eventSource.onopen = () => {
      streamOpen = true;
      setTransportMode("stream");
      onOpen?.();
      closeFallback?.();
      closeFallback = null;
    };

    eventSource.onerror = () => {
      setErrors((count) => count + 1);
      if (streamOpen) {
        streamOpen = false;
        eventSource.close();
      }
      closeFallback ??= startPollingFallback();
    };

    eventSource.addEventListener("state_event", (streamEvent: MessageEvent<string>) => {
      const parsed = parseLiveStateStreamMessage(streamEvent.data);
      if (!parsed || !onEvent(parsed)) {
        return;
      }
      setEventsSeen((count) => count + 1);
      const now = Date.now();
      if (now - lastRefreshRef.current < REFRESH_DEBOUNCE_MS) {
        return;
      }
      lastRefreshRef.current = now;
      void load();
    });

    return () => {
      eventSource.close();
      closeFallback?.();
    };
  }, [paused, load, onEvent, onOpen]);

  return { transportMode, eventsSeen, errors, polls };
}
