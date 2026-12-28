"use client";

import Link from "next/link";
import { useState } from "react";

import { SystemMessage } from "../../components/status";
import { StopRun } from "../../components/stop-run";
import type { StudioChanges, StudioRunningJob } from "../../lib/api-client";
import { CHANGE_LABELS, changeCost, changesTotal, usd } from "../../lib/studio";

type Plan = NonNullable<StudioChanges["plan"]>;

function price(value: number): string {
  return value > 0 ? `about ${usd(value)}` : "no cost";
}

/** What the notes change, shot by shot, with the price. Nothing happens until it is agreed. */
export function ChangePlan({
  productionId,
  changes,
  planning,
  disabled,
  onPlan,
  onAgree,
  job,
  onStop,
}: {
  productionId: string;
  changes: StudioChanges;
  /** The Director is reading the notes, asked here or in another window. */
  planning: boolean;
  disabled: boolean;
  onPlan: () => void;
  onAgree: (planId: string, items: string[], newCap: number | null) => void;
  job: StudioRunningJob | null;
  /** Stop was pressed: look at the changes again. */
  onStop: () => unknown;
}) {
  const { plan } = changes;
  if (planning) {
    return (
      <>
        <p role="status" className="muted">
          The Director is reading your notes and working out which shots they change... You don&apos;t need to stay on
          this page.
        </p>
        {changes.busy === "notes" && (
          <StopRun productionId={productionId} job={job} kind="notes" onChange={onStop} />
        )}
      </>
    );
  }
  if (changes.busy) {
    return (
      <SystemMessage tone="info" title="The studio is working on it">
        The new cut appears here when it is ready. You don&apos;t need to stay on this page.
        <StopRun productionId={productionId} job={job} onChange={onStop} />
      </SystemMessage>
    );
  }
  if (!plan) {
    return changes.open_notes.length > 0 ? (
      <SystemMessage tone="info" title="Your notes are waiting">
        <p>See which shots they change and what that costs. Nothing is filmed yet.</p>
        <button type="button" className="primary-button" disabled={disabled} onClick={onPlan}>
          Work out the changes
        </button>
      </SystemMessage>
    ) : (
      <p className="muted">
        This production is not finished yet.{" "}
        <Link href={`/productions/detail?id=${encodeURIComponent(productionId)}`}>See where it stands</Link>
      </p>
    );
  }
  return <AgreeOnChanges plan={plan} budget={changes.budget} disabled={disabled} onAgree={onAgree} />;
}

/** What the changes cost against what is left, and the cap they would need. */
function costOf(plan: Plan, dropped: string[], budget: StudioChanges["budget"], cap: string | null) {
  const chosen = plan.items.filter((item) => !dropped.includes(item.id));
  const total = changesTotal(plan, chosen);
  const waitingCost = changesTotal(plan, []);
  const overCap = budget.left_usd !== null && total > budget.left_usd + 0.0001;
  const overMonth = budget.monthly_left_usd !== null && total > budget.monthly_left_usd + 0.0001;
  // The smallest cap, in whole cents, that covers the changes.
  const neededCap = Math.ceil(((budget.cost_cap_usd ?? 0) + total - (budget.left_usd ?? 0)) * 100 - 0.001) / 100;
  const newCap = Number(cap ?? neededCap);
  const capCovers = Number.isFinite(newCap) && newCap >= neededCap;
  return { chosen, total, waitingCost, overCap, overMonth, neededCap, newCap, capCovers };
}

function AgreeOnChanges({
  plan,
  budget,
  disabled,
  onAgree,
}: {
  plan: Plan;
  budget: StudioChanges["budget"];
  disabled: boolean;
  onAgree: (planId: string, items: string[], newCap: number | null) => void;
}) {
  const [dropped, setDropped] = useState<string[]>([]);
  // Null until the person types, so that an emptied field stays empty.
  const [cap, setCap] = useState<string | null>(null);
  const { chosen, total, waitingCost, overCap, overMonth, neededCap, newCap, capCovers } = costOf(
    plan,
    dropped,
    budget,
    cap,
  );
  const agree = overCap
    ? "Raise the cap and make the changes"
    : chosen.length > 0
      ? "Make these changes"
      : "Carry on without changes";

  return (
    <section className="change-plan" aria-label="Changes from your notes">
      <h3>What your notes change</h3>
      <Items plan={plan} dropped={dropped} disabled={disabled} onDropped={setDropped} />
      {plan.not_done.length > 0 && (
        <SystemMessage tone="warning" title="Not possible, or not clear">
          <ul>
            {plan.not_done.map((item) => (
              <li key={`${item.note}-${item.reason}`}>
                {item.note}: {item.reason}
              </li>
            ))}
          </ul>
          Add a note below to say it another way.
        </SystemMessage>
      )}
      {waitingCost > 0 && (
        <p className="muted">
          {plan.waiting.length === 1 ? "One shot" : `${plan.waiting.length} shots`} still had to be filmed before
          your notes. The total includes {plan.waiting.length === 1 ? "it" : "them"}.
        </p>
      )}
      <p aria-live="polite">
        <strong>Total: {price(total)}</strong>
        {budget.left_usd !== null && `, with ${usd(budget.left_usd)} left of the ${usd(budget.cost_cap_usd)} cap`}. A new
        shot that fails review is filmed once more, and never past the cap.
      </p>
      {overMonth && (
        <SystemMessage tone="warning" title="Over the monthly cap">
          The studio has {usd(budget.monthly_left_usd)} left this month. Untick some changes, or raise
          STUDIO_MONTHLY_CAP_USD in the studio&apos;s settings file and restart.
        </SystemMessage>
      )}
      {overCap && !overMonth && (
        <div className="field">
          <label htmlFor="changes-cap">New cap for this production (USD), at least {usd(neededCap)}</label>
          <input
            id="changes-cap"
            type="number"
            min={neededCap}
            step="0.01"
            value={cap ?? String(neededCap)}
            disabled={disabled}
            onChange={(event) => setCap(event.target.value)}
          />
        </div>
      )}
      <div className="inline-actions">
        <button
          type="button"
          className="primary-button"
          disabled={disabled || overMonth || (overCap && !capCovers)}
          onClick={() =>
            onAgree(
              plan.id,
              chosen.map((item) => item.id),
              overCap ? newCap : null,
            )
          }
        >
          {agree}
        </button>
      </div>
    </section>
  );
}

/** Each change with its price. Unticked ones are left out. */
function Items({
  plan,
  dropped,
  disabled,
  onDropped,
}: {
  plan: Plan;
  dropped: string[];
  disabled: boolean;
  onDropped: (change: (current: string[]) => string[]) => void;
}) {
  if (plan.items.length === 0) {
    return <p>The studio found nothing in your notes that it can change.</p>;
  }
  return (
    <>
      <p className="muted">Untick anything you don&apos;t want. Shots that aren&apos;t listed stay as they are.</p>
      <ul className="card-list" aria-label="Changes">
        {plan.items.map((item) => (
          <li key={item.id} className="info-card">
            <label className="change-choice">
              <input
                type="checkbox"
                checked={!dropped.includes(item.id)}
                disabled={disabled}
                onChange={(event) =>
                  onDropped((current) =>
                    event.target.checked ? current.filter((id) => id !== item.id) : [...current, item.id],
                  )
                }
              />
              <span>
                <strong>
                  {CHANGE_LABELS[item.kind]}
                  {item.shots.length > 0 && `: ${item.shots.join(", ")}`}
                </strong>{" "}
                ({price(changeCost(plan, item))})
              </span>
            </label>
            <p>{item.change}</p>
            {item.fields.description && (
              <details>
                <summary>The new shot description</summary>
                <p>{item.fields.description}</p>
              </details>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
