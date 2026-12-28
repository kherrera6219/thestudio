"use client";

import { useState } from "react";

import { Panel } from "../../../components/panel";
import { StatusBadge, SystemMessage } from "../../../components/status";
import { StopRun } from "../../../components/stop-run";
import type { StudioProductionDetail } from "../../../lib/api-client";
import { briefLines, suggestedCap } from "../../../lib/producer";
import { usd } from "../../../lib/studio";
import { JobProgress } from "./job-progress";

type RightsReview = {
  clear?: boolean;
  flags?: Array<{ name?: string; reason?: string }>;
  phrase_flags?: string[];
};

export function BriefList({ brief }: { brief: Record<string, unknown> }) {
  return (
    <dl className="brief-list">
      {briefLines(brief).map(({ key, label, value }) => (
        <div key={key} className={value ? undefined : "brief-open"}>
          <dt>{label}</dt>
          <dd>{value || "Still open"}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The brief as it stands, and the two steps that turn it into an order: rights and budget. */
export function BriefPanel({
  production,
  busy,
  cap,
  onCapChange,
  onRights,
  onLock,
  onStop,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  cap: string;
  onCapChange: (value: string) => void;
  onRights: () => void;
  onLock: (capUsd: number, note: string) => void;
  /** Stop was pressed: look at the production again. */
  onStop: () => unknown;
}) {
  const lines = briefLines(production.brief);
  const filled = lines.filter((line) => line.value).length;
  const issues = production.metadata.producer?.issues ?? [];

  return (
    <Panel title="Brief" actions={<span className="muted">{`${filled} of ${lines.length} filled in`}</span>}>
      <BriefList brief={production.brief} />

      {issues.length > 0 && (
        <SystemMessage tone="warning" title="Needed before we can start">
          <ul>
            {issues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        </SystemMessage>
      )}

      <RightsStep production={production} busy={busy} onRights={onRights} onStop={onStop} />
      <BudgetStep production={production} busy={busy} cap={cap} onCapChange={onCapChange} onLock={onLock} />
    </Panel>
  );
}

const rightsOf = (production: StudioProductionDetail) =>
  (production.metadata.rights_review ?? undefined) as RightsReview | undefined;

function RightsFound({ review }: { review: RightsReview | undefined }) {
  if (!review) {
    return <p className="muted">Looks for real people, brands and copyrighted work in the brief.</p>;
  }
  if (review.clear) {
    return (
      <p>
        <StatusBadge tone="healthy">Clear</StatusBadge> No real people, brands or copyrighted work found.
      </p>
    );
  }
  return (
    <SystemMessage tone="warning" title="The rights check found problems">
      <ul>
        {(review.flags ?? []).map((flag, index) => (
          <li key={index}>
            {flag.name}: {flag.reason}
          </li>
        ))}
        {(review.phrase_flags ?? []).map((flag) => (
          <li key={flag}>{flag}</li>
        ))}
      </ul>
    </SystemMessage>
  );
}

function RightsStep({
  production,
  busy,
  onRights,
  onStop,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  onRights: () => void;
  onStop: () => unknown;
}) {
  return (
    <section className="brief-step">
      <h3>Rights check</h3>
      <RightsFound review={rightsOf(production)} />
      <button type="button" className="secondary-button" disabled={busy !== null} onClick={onRights}>
        {busy === "rights" ? "Checking..." : "Run rights check"}
      </button>
      {production.running_job?.kind === "rights" && (
        <>
          <JobProgress job={production.running_job} />
          <p className="muted">The check goes on if you close the page.</p>
          <StopRun
            productionId={production.production_id}
            job={production.running_job}
            kind="rights"
            onChange={onStop}
          />
        </>
      )}
    </section>
  );
}

function lockHint(checked: boolean, capped: boolean): string {
  if (!checked) {
    return "Run the rights check first. Then you can lock the brief.";
  }
  return capped
    ? "The studio stops and asks you before it goes over the cap. Locking opens the next step, the script."
    : "Fill in a spend cap to lock the brief.";
}

function BudgetStep({
  production,
  busy,
  cap,
  onCapChange,
  onLock,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  cap: string;
  onCapChange: (value: string) => void;
  onLock: (capUsd: number, note: string) => void;
}) {
  const [note, setNote] = useState("");
  const rights = rightsOf(production);
  const estimate = production.metadata.producer?.estimate;
  const suggested = suggestedCap(estimate?.total_usd);
  const capValue = Number(cap);
  const capValid = cap.trim() !== "" && Number.isFinite(capValue) && capValue >= 0;
  return (
    <section className="brief-step">
      <h3>Budget</h3>
      {estimate?.total_usd ? (
        <p>
          About <strong>{usd(estimate.total_usd)}</strong>
          {estimate.planned_shots ? ` for ${estimate.planned_shots} shots` : ""}. The script gives a closer number.
        </p>
      ) : (
        <p className="muted">The estimate appears once the length is set.</p>
      )}
      <div className="field-row">
        <div className="field">
          <label htmlFor="cost-cap">Spend cap (USD)</label>
          <input
            id="cost-cap"
            type="number"
            min={0}
            step="0.01"
            value={cap}
            onChange={(event) => onCapChange(event.target.value)}
          />
        </div>
        {suggested !== null && cap !== String(suggested) && (
          <button type="button" className="secondary-button" onClick={() => onCapChange(String(suggested))}>
            {`Use $${suggested}`}
          </button>
        )}
      </div>
      {rights && !rights.clear && (
        <div className="field">
          <label htmlFor="rights-override">Sign-off note</label>
          <input
            id="rights-override"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Why this is fine to make"
            maxLength={2000}
          />
        </div>
      )}
      <button
        type="button"
        className="primary-button"
        disabled={busy !== null || !rights || !capValid}
        aria-describedby="lock-hint"
        onClick={() => onLock(capValue, note.trim())}
      >
        {busy === "lock" ? "Locking..." : "Lock brief and cap"}
      </button>
      <p id="lock-hint" className="muted">
        {lockHint(rights !== undefined, capValid)}
      </p>
    </section>
  );
}
