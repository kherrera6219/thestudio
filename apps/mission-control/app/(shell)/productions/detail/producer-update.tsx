"use client";

import Link from "next/link";

import { SystemMessage } from "../../../components/status";
import { studioAssetUrl, type StudioArtDecision, type StudioProductionDetail } from "../../../lib/api-client";
import { producerUpdate } from "../../../lib/producer";
import { ChatTranscript, ProducerMessage } from "./producer-chat";

const SCRIPT_DECISIONS: Record<string, string> = {
  needs_approval: "The shot list costs more than the cap. Raise the cap or ask for a shorter script.",
  needs_revision: "The Script Editor sent the script back. Rewrite it before we shoot.",
  rights_blocked: "The rights check flagged the script. Rewrite it before we shoot.",
};

/** After the brief is locked, the Producer says where things are and what to press next. */
export function ProducerUpdate({
  production,
  busy,
  running,
  stopped,
  scriptStatus,
  waitingArt,
  cap,
  onCapChange,
  onScript,
  onApprove,
  onProduce,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  running: boolean;
  stopped: boolean;
  scriptStatus: string | null;
  waitingArt: StudioArtDecision[];
  cap: string;
  onCapChange: (value: string) => void;
  onScript: () => void;
  onApprove: (capUsd: number) => void;
  onProduce: (redoReferences?: string[]) => void;
}) {
  const { production_id: productionId, status } = production;
  const shots = production.scenes.reduce((count, scene) => count + scene.shots.length, 0);
  const chat = production.metadata.producer?.chat ?? [];
  const decision = SCRIPT_DECISIONS[scriptStatus ?? ""];
  const capValue = Number(cap);
  const capValid = Number.isFinite(capValue) && capValue > 0;

  return (
    <section className="panel producer-update" aria-label="Producer">
      <ProducerMessage>
        <p aria-live="polite">
          {producerUpdate(production, { shots, running, stopped, artWaiting: waitingArt.length })}
        </p>

        {status === "brief_locked" && decision && (
          <SystemMessage tone="warning" title="The script needs a decision">
            {decision}
          </SystemMessage>
        )}

        {status === "brief_locked" && shots === 0 && (
          <div className="inline-actions">
            <button type="button" className="primary-button" disabled={busy !== null} onClick={onScript}>
              {busy === "script" ? "Writing..." : "Write script and storyboard"}
            </button>
          </div>
        )}
        {status === "brief_locked" && shots > 0 && (
          <>
            <div className="inline-actions">
              <button type="button" className="primary-button" disabled={busy !== null} onClick={() => onProduce()}>
                {busy === "produce" ? "Starting..." : "Make it"}
              </button>
              <button type="button" className="secondary-button" disabled={busy !== null} onClick={onScript}>
                {busy === "script" ? "Writing..." : "Rewrite script"}
              </button>
            </div>
            <div className="field-row">
              <div className="field">
                <label htmlFor="estimate-cap">Approved cap (USD)</label>
                <input
                  id="estimate-cap"
                  type="number"
                  min={0}
                  step="0.01"
                  value={cap}
                  onChange={(event) => onCapChange(event.target.value)}
                />
              </div>
              <button
                type="button"
                className="secondary-button"
                disabled={busy !== null || !capValid}
                onClick={() => onApprove(capValue)}
              >
                Approve estimate
              </button>
            </div>
          </>
        )}

        {waitingArt.length > 0 && (
          <>
            <ul className="card-list" aria-label="Rejected references">
              {waitingArt.map((item) => (
                <li key={item.reference} className="info-card">
                  <h3>
                    <a href={studioAssetUrl(productionId, item.asset_id)} target="_blank" rel="noreferrer">
                      {item.reference.replace(":", ": ")}
                    </a>
                  </h3>
                  <ul>
                    {item.issues.map((issue) => (
                      <li key={issue}>{issue}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
            <div className="inline-actions">
              <button
                type="button"
                className="primary-button"
                disabled={busy !== null}
                onClick={() => onProduce(waitingArt.map((item) => item.reference))}
              >
                Make new versions
              </button>
              <button type="button" className="secondary-button" disabled={busy !== null} onClick={() => onProduce()}>
                Continue with these
              </button>
            </div>
          </>
        )}

        {status === "in_production" && stopped && waitingArt.length === 0 && (
          <div className="inline-actions">
            <button type="button" className="primary-button" disabled={busy !== null} onClick={() => onProduce()}>
              {busy === "produce" ? "Starting..." : "Carry on"}
            </button>
          </div>
        )}
        {(status === "in_review" || status === "delivered") && (
          <div className="inline-actions">
            <Link href="/screening" className="primary-button shell-link-button">
              Open the screening room
            </Link>
          </div>
        )}
      </ProducerMessage>

      {chat.length > 0 && (
        <details className="chat-history">
          <summary>How we got to the brief</summary>
          <ChatTranscript chat={chat} />
        </details>
      )}
    </section>
  );
}
