"use client";

import Link from "next/link";

import { SystemMessage } from "../../../components/status";
import { StopRun } from "../../../components/stop-run";
import {
  studioAssetUrl,
  type StudioArtDecision,
  type StudioInterruptedRun,
  type StudioMissingReference,
  type StudioProductionDetail,
  type StudioStoppedRun,
} from "../../../lib/api-client";
import { formatDateTime } from "../../../lib/format";
import { producerUpdate, scriptStatus } from "../../../lib/producer";
import { capStop, usd } from "../../../lib/studio";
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
  notesWaiting,
  interrupted,
  stoppedRun,
  waitingArt,
  missing,
  cap,
  onCapChange,
  onScript,
  onApprove,
  onProduce,
  onStop,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  running: boolean;
  stopped: boolean;
  notesWaiting: boolean;
  interrupted: StudioInterruptedRun | null;
  stoppedRun: StudioStoppedRun | null;
  waitingArt: StudioArtDecision[];
  missing: StudioMissingReference[];
  cap: string;
  onCapChange: (value: string) => void;
  onScript: () => void;
  onApprove: (capUsd: number) => void;
  onProduce: (redoReferences?: string[], filmWithout?: string[]) => void;
  /** Stop was pressed: look at the production again. */
  onStop: () => unknown;
}) {
  const { production_id: productionId, status } = production;
  const job = production.running_job ?? null;
  const writing = job?.kind === "script" || job?.kind === "storyboard";
  const shots = production.scenes.reduce((count, scene) => count + scene.shots.length, 0);
  const chat = production.metadata.producer?.chat ?? [];
  const decision = SCRIPT_DECISIONS[scriptStatus(production.metadata)];
  const capValue = Number(cap);
  const capValid = Number.isFinite(capValue) && capValue > 0;
  const stoppedBy = status === "in_production" && stopped && !notesWaiting && !interrupted && !stoppedRun ? capStop(production) : null;
  // The cap can only be raised where the studio is waiting for that answer.
  const canRaiseCap =
    (status === "brief_locked" && Boolean(production.metadata.cost_hold)) || stoppedBy === "production";
  const raiseValid = capValid && (stoppedBy === null || capValue > (production.cost_cap_usd ?? 0));

  return (
    <section className="panel producer-update" aria-label="Producer">
      <ProducerMessage>
        <p aria-live="polite">
          {producerUpdate(production, { shots, running, stopped, artWaiting: waitingArt.length, notesWaiting, interrupted: interrupted !== null, stopping: Boolean(job?.stop_requested_at), stoppedByYou: stoppedRun !== null, writing: writing ? (job?.step ?? "writing the script") : null })}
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
            <div className="inline-actions">
              <button type="button" className="primary-button" disabled={busy !== null} onClick={() => onProduce()}>
                {busy === "produce" ? "Starting..." : "Make it"}
              </button>
              <button type="button" className="secondary-button" disabled={busy !== null} onClick={onScript}>
                {busy === "script" ? "Writing..." : "Rewrite script"}
              </button>
            </div>
        )}
        {interrupted && (
          <SystemMessage tone="warning" title="The last run was interrupted">
            It broke off{interrupted.step ? ` while ${interrupted.step}` : ""} on {formatDateTime(interrupted.at)} (
            {interrupted.reason}). Nothing is lost; press <strong>Carry on</strong> to film only what is missing.
            {interrupted.request_id && ` Reference: ${interrupted.request_id}`}
          </SystemMessage>
        )}
        {stoppedRun && (
          <SystemMessage tone="info" title="Stopped">
            Carry on makes only what is missing.
            {stoppedRun.now && stoppedRun.open_orders > 0
              ? ` ${stoppedRun.open_orders === 1 ? "One job" : `${stoppedRun.open_orders} jobs`} already sent ${stoppedRun.open_orders === 1 ? "was" : "were"} given up and counted at the estimated price.`
              : ""}
          </SystemMessage>
        )}
        {stoppedBy && (
          <SystemMessage tone="warning" title="The spending cap stopped the shoot">
            {stoppedBy === "production"
              ? `The next clip would go over the ${usd(production.cost_cap_usd)} cap for this production. Raise the cap, then carry on.`
              : "The next clip would go over the studio's monthly cap. Raise STUDIO_MONTHLY_CAP_USD in the studio's settings file and restart, or carry on next month."}
          </SystemMessage>
        )}
        {canRaiseCap && (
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
              disabled={busy !== null || !raiseValid}
              onClick={() => onApprove(capValue)}
            >
              {stoppedBy ? "Raise the cap" : "Approve estimate"}
            </button>
          </div>
        )}

        {missing.length > 0 && waitingArt.length === 0 && (
          <>
            <SystemMessage tone="warning" title="Some reference pictures are missing">
              <p>Nothing was filmed. Without its picture, a character or place can look different in every shot.</p>
              <ul aria-label="Missing references">
                {missing.map((item) => (
                  <li key={item.reference}>
                    <strong>{item.reference.replace(":", ": ")}</strong>: {item.reason}
                  </li>
                ))}
              </ul>
            </SystemMessage>
            <div className="inline-actions">
              <button
                type="button"
                className="primary-button"
                disabled={busy !== null}
                onClick={() => onProduce(missing.filter((item) => item.remake).map((item) => item.reference))}
              >
                Try again
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={busy !== null}
                onClick={() => onProduce([], missing.map((item) => item.reference))}
              >
                Film without {missing.length === 1 ? "it" : "them"}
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

        {status === "in_production" && stopped && !notesWaiting && waitingArt.length === 0 && missing.length === 0 && (
          <div className="inline-actions">
            <button type="button" className="primary-button" disabled={busy !== null} onClick={() => onProduce()}>
              {busy === "produce" ? "Starting..." : "Carry on"}
            </button>
          </div>
        )}
        {(running || job) && (
          <StopRun productionId={productionId} job={job} kind={job?.kind} onChange={onStop} />
        )}
        {(status === "in_review" || status === "delivered" || (notesWaiting && !running)) && (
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
