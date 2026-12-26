"use client";

import { useEffect, useMemo, useState } from "react";

import type { BusEventRecord } from "../../lib/types";

const SPARKLINE_BUCKETS = 60; // 60 one-second buckets = 60s rolling window
const SPARKLINE_W = 200;
const SPARKLINE_H = 40;

/** 5E — SVG sparkline showing events/sec over the last 60 seconds. */
export function BusSparkline({ events }: { events: BusEventRecord[] }) {
  // Clock read once per second, so the line keeps sliding even when no new
  // events arrive (and render stays pure).
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const buckets = useMemo(() => {
    const counts = new Array<number>(SPARKLINE_BUCKETS).fill(0);
    for (const ev of events) {
      const age = Math.floor((now - new Date(ev.ts).getTime()) / 1000);
      if (age >= 0 && age < SPARKLINE_BUCKETS) {
        counts[SPARKLINE_BUCKETS - 1 - age]++;
      }
    }
    return counts;
  }, [events, now]);

  const max = Math.max(...buckets, 1);
  const points = buckets
    .map((count, i) => {
      const x = (i / (SPARKLINE_BUCKETS - 1)) * SPARKLINE_W;
      const y = SPARKLINE_H - (count / max) * SPARKLINE_H;
      return `${x},${y}`;
    })
    .join(" ");

  const messagesPerSecond = useMemo(() => {
    if (events.length === 0) return 0;
    const recent = events.filter(
      (ev) => now - new Date(ev.ts).getTime() <= 10_000,
    ).length;
    return Math.round((recent / 10) * 10) / 10;
  }, [events, now]);

  return (
    <div className="bus-sparkline-wrap">
      <div className="bus-rate-label" aria-label={`${messagesPerSecond} messages per second`}>
        {messagesPerSecond}
        <span className="bus-rate-unit"> msg/s</span>
      </div>
      <svg
        className="bus-sparkline-svg"
        width={SPARKLINE_W}
        height={SPARKLINE_H}
        viewBox={`0 0 ${SPARKLINE_W} ${SPARKLINE_H}`}
        aria-hidden="true"
        role="presentation"
      >
        <polyline
          points={points}
          fill="none"
          stroke="var(--accent)"
          strokeWidth="1.5"
          strokeLinejoin="round"
          strokeLinecap="round"
          opacity="0.85"
        />
        {/* Fill area under line */}
        <polyline
          points={`0,${SPARKLINE_H} ${points} ${SPARKLINE_W},${SPARKLINE_H}`}
          fill="var(--accent)"
          fillOpacity="0.12"
          stroke="none"
        />
      </svg>
      <p className="bus-sparkline-label muted">60s window</p>
    </div>
  );
}
