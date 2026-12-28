"use client";

import { useState } from "react";

import { SystemMessage } from "../../../components/status";
import type { StudioProductionDetail } from "../../../lib/api-client";
import { scriptStatus } from "../../../lib/producer";
import type { Produce } from "./rejected-references";

const SCRIPT_DECISIONS: Record<string, string> = {
  needs_approval: "The shot list costs more than the cap. Raise the cap or ask for a shorter script.",
  needs_revision: "The Script Editor sent the script back. Rewrite it before we shoot.",
  rights_blocked: "The rights check flagged the script. Rewrite it before we shoot.",
};

function writeWords(busy: string | null, shots: number, wish: string): string {
  if (busy === "script") return "Writing...";
  if (shots === 0) return "Write script and storyboard";
  return wish ? "Rewrite with these notes" : "Rewrite script";
}

/** The script: write it, change it with notes, or go on to the filming. */
export function ScriptStep({
  production,
  busy,
  shots,
  onScript,
  onProduce,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  shots: number;
  /** Empty notes ask for a new script. */
  onScript: (notes: string) => void;
  onProduce: Produce;
}) {
  const decision = SCRIPT_DECISIONS[scriptStatus(production.metadata)];
  const review = (production.metadata.script as { review?: { checked_by?: string } } | null | undefined)?.review;
  const [notes, setNotes] = useState("");
  const wish = notes.trim();
  return (
    <>
      {decision && (
        <SystemMessage tone="warning" title="The script needs a decision">
          {decision}
        </SystemMessage>
      )}
      {shots > 0 && !busy && review?.checked_by === "rules" && (
        <SystemMessage tone="info" title="The Script Editor did not answer">
          Only the length and the form of the script were checked. Read it yourself before you start filming, or have it
          written again.
        </SystemMessage>
      )}
      <div className="inline-actions">
        {shots > 0 && (
          <button type="button" className="primary-button" disabled={busy !== null} onClick={() => onProduce()}>
            {busy === "produce" ? "Starting..." : "Start filming"}
          </button>
        )}
        <button
          type="button"
          className={shots > 0 ? "secondary-button" : "primary-button"}
          disabled={busy !== null}
          onClick={() => onScript(shots > 0 ? wish : "")}
        >
          {writeWords(busy, shots, wish)}
        </button>
      </div>
      {shots > 0 && busy !== "script" && (
        <div className="field script-notes">
          <label htmlFor="script-notes">What should change in the script?</label>
          <textarea
            id="script-notes"
            rows={2}
            maxLength={2000}
            placeholder="For example: make the ending funnier"
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
          />
          <p className="muted">
            {wish
              ? "The writers keep everything you do not mention."
              : "Leave it empty and the writers start over with a new script."}{" "}
            To change one shot, edit it in the storyboard below.
          </p>
        </div>
      )}
    </>
  );
}
