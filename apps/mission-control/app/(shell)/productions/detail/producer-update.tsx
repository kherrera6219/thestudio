"use client";

import Link from "next/link";

import { SystemMessage } from "../../../components/status";
import { StopRun } from "../../../components/stop-run";
import {
  studioAssetUrl,
  type StudioArtDecision,
  type StudioMissingReference,
  type StudioProductionDetail,
} from "../../../lib/api-client";
import { formatDateTime } from "../../../lib/format";
import { plainName, producerUpdate, scriptStatus } from "../../../lib/producer";
import { usd } from "../../../lib/studio";
import { JobProgress } from "./job-progress";
import { ChatTranscript, ProducerMessage } from "./producer-chat";
import type { Situation } from "./situation";

/** "character:mara" is a reference picture of the character Mara. */
const referenceName = (reference: string): string => plainName(reference.replace(":", ": "));

const SCRIPT_DECISIONS: Record<string, string> = {
  needs_approval: "The shot list costs more than the cap. Raise the cap or ask for a shorter script.",
  needs_revision: "The Script Editor sent the script back. Rewrite it before we shoot.",
  rights_blocked: "The rights check flagged the script. Rewrite it before we shoot.",
};

type Produce = (redoReferences?: string[], filmWithout?: string[]) => void;

/** After the brief is locked, the Producer says where things are and what to press next. */
export function ProducerUpdate({
  production,
  busy,
  situation,
  cap,
  onCapChange,
  onScript,
  onApprove,
  onProduce,
  onStop,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  situation: Situation;
  cap: string;
  onCapChange: (value: string) => void;
  onScript: () => void;
  onApprove: (capUsd: number) => void;
  onProduce: Produce;
  /** Stop was pressed: look at the production again. */
  onStop: () => unknown;
}) {
  const { status } = production;
  const { running, stoppedBy } = situation;
  const shots = production.scenes.reduce((count, scene) => count + scene.shots.length, 0);

  return (
    <section className="panel producer-update" aria-label="Producer">
      <ProducerMessage>
        <p aria-live="polite">{wordsFor(production, situation, shots)}</p>

        {production.running_job && <JobProgress job={production.running_job} />}
        {status === "brief_locked" && (
          <ScriptStep production={production} busy={busy} shots={shots} onScript={onScript} onProduce={onProduce} />
        )}
        <LastRun production={production} situation={situation} />
        {canRaiseCap(production, situation) && (
          <CapField
            cap={cap}
            above={stoppedBy ? (production.cost_cap_usd ?? 0) : 0}
            label={stoppedBy ? "Raise the cap" : "Approve estimate"}
            busy={busy}
            onCapChange={onCapChange}
            onApprove={onApprove}
          />
        )}
        <References productionId={production.production_id} situation={situation} busy={busy} onProduce={onProduce} />
        {canCarryOn(production, situation) && (
          <div className="inline-actions">
            <button type="button" className="primary-button" disabled={busy !== null} onClick={() => onProduce()}>
              {busy === "produce" ? "Starting..." : "Carry on"}
            </button>
          </div>
        )}
        {(running || production.running_job) && (
          <StopRun
            productionId={production.production_id}
            job={production.running_job ?? null}
            kind={production.running_job?.kind}
            onChange={onStop}
          />
        )}
        {canScreen(status, situation) && (
          <div className="inline-actions">
            <Link href="/screening" className="primary-button shell-link-button">
              Open the screening room
            </Link>
          </div>
        )}
      </ProducerMessage>

      <BriefHistory production={production} />
    </section>
  );
}

function BriefHistory({ production }: { production: StudioProductionDetail }) {
  const chat = production.metadata.producer?.chat ?? [];
  return chat.length === 0 ? null : (
    <details className="chat-history">
      <summary>How we got to the brief</summary>
      <ChatTranscript chat={chat} />
    </details>
  );
}

function wordsFor(production: StudioProductionDetail, situation: Situation, shots: number): string {
  const job = production.running_job;
  const writing = job?.kind === "script" || job?.kind === "storyboard";
  return producerUpdate(production, {
    shots,
    running: situation.running,
    stopped: situation.stopped,
    artWaiting: situation.waitingArt.length,
    notesWaiting: situation.notesWaiting,
    interrupted: situation.interrupted !== null,
    stopping: Boolean(job?.stop_requested_at),
    stoppedByYou: situation.stoppedRun !== null,
    writing: writing ? (job.step ?? "writing the script") : null,
  });
}

/** The cap can only be raised where the studio is waiting for that answer. */
function canRaiseCap({ status, metadata }: StudioProductionDetail, { stoppedBy }: Situation): boolean {
  return (status === "brief_locked" && Boolean(metadata.cost_hold)) || stoppedBy === "production";
}

function canCarryOn({ status }: StudioProductionDetail, { stopped, notesWaiting, waitingArt, missing }: Situation) {
  return (
    status === "in_production" && stopped && !notesWaiting && waitingArt.length === 0 && missing.length === 0
  );
}

function canScreen(status: string, { notesWaiting, running }: Situation): boolean {
  return status === "in_review" || status === "delivered" || (notesWaiting && !running);
}

function ScriptStep({
  production,
  busy,
  shots,
  onScript,
  onProduce,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  shots: number;
  onScript: () => void;
  onProduce: Produce;
}) {
  const decision = SCRIPT_DECISIONS[scriptStatus(production.metadata)];
  const write = busy === "script" ? "Writing..." : shots > 0 ? "Rewrite script" : "Write script and storyboard";
  return (
    <>
      {decision && (
        <SystemMessage tone="warning" title="The script needs a decision">
          {decision}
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
          onClick={onScript}
        >
          {write}
        </button>
      </div>
    </>
  );
}

/** Why the last run ended before the cut was finished. */
function LastRun({
  production,
  situation: { interrupted, stoppedRun, stoppedBy },
}: {
  production: StudioProductionDetail;
  situation: Situation;
}) {
  return (
    <>
      {interrupted && (
        <SystemMessage tone="warning" title="The last run was interrupted">
          It broke off{interrupted.step ? ` while ${interrupted.step}` : ""} on {formatDateTime(interrupted.at)} (
          {interrupted.reason}). Nothing is lost; press <strong>Carry on</strong> to film only what is missing.
          {interrupted.request_id && ` Reference: ${interrupted.request_id}`}
        </SystemMessage>
      )}
      {stoppedRun && (
        <SystemMessage tone="info" title="Stopped">
          Carry on makes only what is missing.{stoppedRun.now ? givenUp(stoppedRun.open_orders) : ""}
        </SystemMessage>
      )}
      {stoppedBy && (
        <SystemMessage tone="warning" title="The spending cap stopped the shoot">
          {stoppedBy === "production"
            ? `The next clip would go over the ${usd(production.cost_cap_usd)} cap for this production. Raise the cap, then carry on.`
            : "The next clip would go over the studio's monthly cap. Raise STUDIO_MONTHLY_CAP_USD in the studio's settings file and restart, or carry on next month."}
        </SystemMessage>
      )}
    </>
  );
}

function givenUp(orders: number): string {
  if (orders <= 0) return "";
  const jobs = orders === 1 ? "One job already sent was" : `${orders} jobs already sent were`;
  return ` ${jobs} given up and counted at the estimated price.`;
}

function CapField({
  cap,
  above,
  label,
  busy,
  onCapChange,
  onApprove,
}: {
  cap: string;
  /** The new cap has to be higher than this. */
  above: number;
  label: string;
  busy: string | null;
  onCapChange: (value: string) => void;
  onApprove: (capUsd: number) => void;
}) {
  const value = Number(cap);
  return (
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
        disabled={busy !== null || !Number.isFinite(value) || value <= above}
        onClick={() => onApprove(value)}
      >
        {label}
      </button>
    </div>
  );
}

/** The reference pictures that need an answer before anything is filmed. */
function References({
  productionId,
  situation: { waitingArt, missing },
  busy,
  onProduce,
}: {
  productionId: string;
  situation: Situation;
  busy: string | null;
  onProduce: Produce;
}) {
  if (waitingArt.length > 0) {
    return (
      <RejectedReferences productionId={productionId} waitingArt={waitingArt} busy={busy} onProduce={onProduce} />
    );
  }
  return missing.length > 0 ? <MissingReferences missing={missing} busy={busy} onProduce={onProduce} /> : null;
}

function MissingReferences({
  missing,
  busy,
  onProduce,
}: {
  missing: StudioMissingReference[];
  busy: string | null;
  onProduce: Produce;
}) {
  return (
    <>
      <SystemMessage tone="warning" title="Some reference pictures are missing">
        <p>Nothing was filmed. Without its picture, a character or place can look different in every shot.</p>
        <ul aria-label="Missing references">
          {missing.map((item) => (
            <li key={item.reference}>
              <strong>{referenceName(item.reference)}</strong>: {item.reason}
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
  );
}

function RejectedReferences({
  productionId,
  waitingArt,
  busy,
  onProduce,
}: {
  productionId: string;
  waitingArt: StudioArtDecision[];
  busy: string | null;
  onProduce: Produce;
}) {
  return (
    <>
      <ul className="card-list" aria-label="Rejected references">
        {waitingArt.map((item) => (
          <li key={item.reference} className="info-card">
            <h3>
              <a href={studioAssetUrl(productionId, item.asset_id)} target="_blank" rel="noreferrer">
                {referenceName(item.reference)}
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
  );
}
