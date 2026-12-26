"use client";

import { useState } from "react";

import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { createDiagnosticReport, errorWords } from "../../lib/api-client";
import {
  desktopErrorWords,
  electronMakeSupportFile,
  shellOpenArtifactDir,
  type SupportFileResult,
} from "../../lib/electron-bridge";
import { downloadJson } from "../../lib/export";
import { useIsElectron } from "../../lib/use-is-electron";

/** One file for whoever helps with a problem. It is saved here and sent nowhere. */
export function SupportPanel({ title }: { title: string }) {
  const inElectron = useIsElectron();
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<SupportFileResult | null>(null);
  const [downloaded, setDownloaded] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const make = async () => {
    setBusy(true);
    setError(null);
    setMade(null);
    setDownloaded(null);
    try {
      const result = await electronMakeSupportFile();
      if (result) {
        setMade(result);
      } else {
        const report = await createDiagnosticReport();
        downloadJson(report, report.name);
        setDownloaded(`${report.name}.json`);
      }
    } catch (reason) {
      setError(inElectron ? desktopErrorWords(reason) : errorWords(reason, "The file could not be made. Try again."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel
      title={title}
      description="One file that says how your studio is doing, for someone who helps you with a problem."
    >
      <p>
        It holds no keys, passwords, film titles, scripts, prompts, names or email addresses. It is saved on this
        PC and sent nowhere: you decide who gets it.
      </p>
      {!inElectron && (
        <p className="help-text">
          The desktop app makes a fuller file, also when the studio&apos;s services don&apos;t answer.
        </p>
      )}
      <div className="inline-actions">
        <button type="button" className="secondary-button" onClick={() => void make()} disabled={busy}>
          {busy ? "Making the file…" : "Make a support file"}
        </button>
      </div>
      <div aria-live="polite">
        {downloaded && (
          <SystemMessage tone="success" title="The support file is with your downloads">
            {downloaded}
          </SystemMessage>
        )}
        {made && (
          <>
            <SystemMessage
              tone="success"
              title="The support file is saved"
              action={
                <button type="button" className="secondary-button" onClick={() => void shellOpenArtifactDir(made.path)}>
                  Open the folder
                </button>
              }
            >
              <span className="mono-id">{made.path}</span>
            </SystemMessage>
            <h3>What is in it</h3>
            <ul className="summary-list" aria-label="In the support file">
              {made.contents.map(({ name, about, missing }) => (
                <li key={name}>
                  <strong>{name}</strong>
                  <span>{missing ? `Not in it. ${missing}` : `${about}.`}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
      {error && (
        <SystemMessage tone="critical" title="There is no support file">
          {error}
        </SystemMessage>
      )}
    </Panel>
  );
}
