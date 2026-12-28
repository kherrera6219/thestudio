"use client";

import Link from "next/link";

import { SystemMessage } from "../../../components/status";
import { StopRun } from "../../../components/stop-run";
import {
  type StudioMissingReference,
  type StudioProductionDetail,
} from "../../../lib/api-client";
import { formatDateTime } from "../../../lib/format";
import { producerUpdate, scriptStatus } from "../../../lib/producer";
import { usd } from "../../../lib/studio";
import { FixPlan, useFixPlan } from "./fix-plan";
import { JobProgress } from "./job-progress";
import { type Produce, referenceName, RejectedReferences } from "./rejected-references";
import { ChatTranscript, ProducerMessage } from "./producer-chat";
import type { Situation } from "./situation";

const SCRIPT_DECISIONS: Record<string, string> = {
  needs_approval: "The shot list costs more than the cap. Raise the cap or ask for a shorter script.",
  needs_revision: "The Script Editor sent the script back. Rewrite it before we shoot.",
  rights_blocked: "The rights check flagged the script. Rewrite it before we shoot.",
};

/** After the brief is locked, the Producer says where things are and what to press next. */
export function ProducerUpdate({
  production,
  busy,
  situation,
  unchecked = [],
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
  /** Reference pictures no model has looked at. */
  unchecked?: string[];
  cap: string;
  onCapChange: (value: string) => void;
  onScript: () => void;
  onApprove: (capUsd: number) => void;
  onProduce: Produce;
  /** Stop was pressed: look at the production again. */
  onStop: () => unknown;
}) {
  const { status } = production;
  const carryOn = canCarryOn(production, situation);
  const next = useFixPlan(production.production_id, production.updated_at, carryOn && situation.refusal === null);
  const newCap = next.plan?.suggested_cap_usd ?? null;
  const raiseCap = canRaiseCap(production, situation) || newCap !== null;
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
        {status === "in_production" && unchecked.length > 0 && <UncheckedPictures subjects={unchecked} />}
        <FixPlan {...next} />
        {raiseCap && (
          <CapStep
            production={production}
            cap={cap}
            suggested={newCap}
            busy={busy}
            onCapChange={onCapChange}
            onApprove={onApprove}
          />
        )}
        <References productionId={production.production_id} situation={situation} busy={busy} onProduce={onProduce} />
        {carryOn && <CarryOn busy={busy} refusal={situation.refusal} onProduce={onProduce} />}
        <RunOrScreen production={production} situation={situation} onStop={onStop} />
      </ProducerMessage>

      <BriefHistory production={production} />
    </section>
  );
}

function CarryOn({ busy, refusal, onProduce }: { busy: string | null; refusal: string | null; onProduce: Produce }) {
  return (
    <div className="inline-actions">
      <button
        type="button"
        className={refusal ? "secondary-button" : "primary-button"}
        disabled={busy !== null}
        onClick={() => onProduce()}
      >
        {carryOnWords(busy, refusal)}
      </button>
    </div>
  );
}

/** Stop what runs, or watch what is finished. */
function RunOrScreen({
  production,
  situation,
  onStop,
}: {
  production: StudioProductionDetail;
  situation: Situation;
  onStop: () => unknown;
}) {
  const job = production.running_job ?? null;
  return (
    <>
      {(situation.running || job) && (
        <StopRun productionId={production.production_id} job={job} kind={job?.kind} onChange={onStop} />
      )}
      {canScreen(production.status, situation) && (
        <div className="inline-actions">
          <Link href="/screening" className="primary-button shell-link-button">
            Open the screening room
          </Link>
        </div>
      )}
    </>
  );
}

function UncheckedPictures({ subjects }: { subjects: string[] }) {
  return (
    <SystemMessage tone="warning" title="Nobody checked some reference pictures">
      The Art Reviewer did not answer about {subjects.map(referenceName).join(", ")}, so the film uses the first picture
      made. Look at it under Made so far: every shot copies it.
    </SystemMessage>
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
    refused: situation.refusal !== null,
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

function carryOnWords(busy: string | null, refusal: string | null): string {
  if (busy === "produce") return "Starting...";
  return refusal ? "Try again" : "Carry on";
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
  const review = (production.metadata.script as { review?: { checked_by?: string } } | null | undefined)?.review;
  const write = busy === "script" ? "Writing..." : shots > 0 ? "Rewrite script" : "Write script and storyboard";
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
  situation: { interrupted, stoppedRun, stoppedBy, refusal },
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
      {refusal && (
        <SystemMessage tone="critical" title="The video service does not accept the orders">
          <p>It gives this answer to every shot, so the studio stopped after the first ones. No video was charged.</p>
          <p>{refusal}</p>
          <p>
            Trying again helps only after the cause is gone: a key or model setting that was corrected, or a newer
            version of theStudio.
          </p>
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

/** Approve the estimate, or raise the cap while filming, with a cap that fits the plan. */
function CapStep({
  production,
  suggested,
  ...field
}: {
  production: StudioProductionDetail;
  cap: string;
  suggested: number | null;
  busy: string | null;
  onCapChange: (value: string) => void;
  onApprove: (capUsd: number) => void;
}) {
  const filming = production.status === "in_production";
  return (
    <>
      {suggested !== null && (
        <p>
          The plan does not fit under the {usd(production.cost_cap_usd)} cap with room for a retake. A cap of{" "}
          {usd(suggested)} does. The studio spends only what it needs, and stops at the cap you set.
        </p>
      )}
      <CapField
        {...field}
        suggested={suggested}
        above={filming ? (production.cost_cap_usd ?? 0) : 0}
        label={filming ? "Raise the cap" : "Approve estimate"}
      />
    </>
  );
}

function CapField({
  cap,
  above,
  label,
  suggested,
  busy,
  onCapChange,
  onApprove,
}: {
  cap: string;
  /** The new cap has to be higher than this. */
  above: number;
  label: string;
  /** A cap that fits the plan, to take with one press. */
  suggested: number | null;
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
      {suggested !== null && (
        <button
          type="button"
          className="secondary-button"
          disabled={busy !== null}
          onClick={() => {
            onCapChange(String(suggested));
            onApprove(suggested);
          }}
        >
          Raise it to {usd(suggested)}
        </button>
      )}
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
