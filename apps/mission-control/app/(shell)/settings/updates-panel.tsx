"use client";

import { useState } from "react";

import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage, type StatusTone } from "../../components/status";
import { desktopErrorWords, electronUpdate, type UpdateAction, type UpdateStatus } from "../../lib/electron-bridge";
import { formatDateTime } from "../../lib/format";
import { useIsElectron } from "../../lib/use-is-electron";
import { useLoadData } from "../../lib/use-load-data";

const POLL_MS = 1000;
const IDLE_POLL_MS = 60_000;

const BADGES: Record<UpdateStatus["state"], { tone: StatusTone; text: string }> = {
  idle: { tone: "neutral", text: "Not checked yet" },
  checking: { tone: "info", text: "Checking" },
  current: { tone: "healthy", text: "Up to date" },
  available: { tone: "info", text: "Update available" },
  downloading: { tone: "info", text: "Downloading" },
  ready: { tone: "info", text: "Ready to install" },
  failed: { tone: "critical", text: "Check refused" },
};

function explain(status: UpdateStatus): string {
  switch (status.state) {
    case "available":
      return status.canInstall
        ? `Version ${status.newVersion} is available. You are asked again before it is installed.`
        : `Version ${status.newVersion} is available. This app cannot check whether it is genuine, so get it from the release page yourself.`;
    case "downloading":
      return `Version ${status.newVersion} is being downloaded. ${Math.floor((status.progress ?? 0) * 100)}% done.`;
    case "ready":
      return `Version ${status.newVersion} was downloaded and checked. Installing it closes the app.`;
    default:
      return status.checkedAt ? `Last checked on ${formatDateTime(status.checkedAt)}.` : "";
  }
}

/** The version, and whether there is a newer one. The desktop app does the work. */
export function UpdatesPanel({ title }: { title: string }) {
  const inElectron = useIsElectron();
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const busy = status?.state === "checking" || status?.state === "downloading";

  const ask = async (action: UpdateAction) => {
    if (action !== "status") setAsking(true);
    try {
      setStatus(await electronUpdate(action));
      if (action !== "status") setError(null);
    } catch (problem) {
      setError(desktopErrorWords(problem));
    } finally {
      if (action !== "status") setAsking(false);
    }
  };
  useLoadData(() => (inElectron ? ask("status") : undefined), {
    intervalMs: inElectron ? (busy ? POLL_MS : IDLE_POLL_MS) : undefined,
    key: `${inElectron} ${busy}`,
  });

  const problem = error ?? status?.error;

  return (
    <Panel title={title}>
      <p className="eyebrow">Current version</p>
      <p className="mono-id">{inElectron ? (status?.version ?? "…") : (process.env.NEXT_PUBLIC_APP_VERSION ?? "unknown")}</p>
      {!inElectron && (
        <p className="help-text">The desktop app looks for updates. In a browser you see the version that it runs.</p>
      )}
      {status && (
        <>
          <UpdateState status={status} problem={problem} />
          <UpdateActions status={status} disabled={asking || busy} onAsk={(action) => void ask(action)} />
          <label className="inline-toggle">
            <input
              type="checkbox" checked={status.check} disabled={asking}
              onChange={(event) => void ask(event.target.checked ? "on" : "off")}
            />
            <span>Look for a new version once a day</span>
          </label>
          <p className="help-text">
            The check reads one public file on GitHub. It sends nothing about you, this PC or your films; GitHub
            sees the internet address it comes from, as with any page you open.
          </p>
        </>
      )}
    </Panel>
  );
}

function UpdateActions({
  status,
  disabled,
  onAsk,
}: {
  status: UpdateStatus;
  disabled: boolean;
  onAsk: (action: UpdateAction) => void;
}) {
  const button = (action: UpdateAction, text: string, primary = false) => (
    <button
      type="button" className={primary ? "primary-button" : "secondary-button"} disabled={disabled}
      onClick={() => onAsk(action)}
    >
      {text}
    </button>
  );
  return (
    <div className="inline-actions">
      {status.state === "ready" && button("install", "Install", true)}
      {status.state === "available" && status.canInstall && button("download", "Download", true)}
      {status.newVersion && button("page", "See what is new")}
      {status.state !== "ready" && button("check", "Check now")}
    </div>
  );
}

function UpdateState({ status, problem }: { status: UpdateStatus; problem: string | null | undefined }) {
  return (
    <>
      <p className="help-text">
        {status.release
          ? "A release. Its services are checked by their fingerprints before they start."
          : "Built on a PC from source. Its services are the ones that were built with it."}
      </p>
      <p aria-live="polite">
        <StatusBadge tone={BADGES[status.state].tone}>{BADGES[status.state].text}</StatusBadge> {explain(status)}
      </p>
      <div aria-live="polite">
        {problem && (
          <SystemMessage tone={status.state === "failed" ? "critical" : "warning"} title="The update did not go on">
            {problem}
          </SystemMessage>
        )}
      </div>
    </>
  );
}
