"use client";

import { useState } from "react";

import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { desktopErrorWords, electronNotificationsEnabled } from "../../lib/electron-bridge";
import { useIsElectron } from "../../lib/use-is-electron";
import { useLoadData } from "../../lib/use-load-data";

/** Windows notifications, on or off. Only the desktop app shows them. */
export function NotificationsPanel({ title }: { title: string }) {
  const inElectron = useIsElectron();
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);

  const ask = async (wanted?: boolean) => {
    try {
      setEnabled(await electronNotificationsEnabled(wanted));
      setError(null);
    } catch (reason) {
      setError(desktopErrorWords(reason));
    }
  };
  useLoadData(() => (inElectron ? ask() : undefined), { key: String(inElectron) });

  if (!inElectron) return null;
  return (
    <Panel title={title} description="Windows tells you when the studio needs you, also when this window is closed.">
      <label className="inline-toggle" style={{ marginLeft: 0 }}>
        <input
          type="checkbox"
          checked={enabled ?? false}
          disabled={enabled === null}
          onChange={(event) => void ask(event.target.checked)}
        />
        Tell me about trouble
      </label>
      <p className="help-text">
        When a service stops, the disk is nearly full, a job fails, the last backup is old or a spending cap is
        nearly used. Each is told once.
      </p>
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
        </SystemMessage>
      )}
    </Panel>
  );
}
