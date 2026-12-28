"use client";

import { useEffect, useState } from "react";

import { getStudioFixPlan, type StudioFixPlan, type StudioPlannedShot } from "../../../lib/api-client";
import { usd } from "../../../lib/studio";

const REASONS: Record<StudioPlannedShot["reason"], string> = {
  review: "The quality check sent it back.",
  shape: "Its picture has the wrong shape for this film.",
  refused: "It was not filmed the last time.",
  new: "It was not filmed yet.",
};

/** What Carry on would film. Asked for again whenever the production has changed. */
export function useFixPlan(productionId: string, updatedAt: string, wanted: boolean) {
  const [plan, setPlan] = useState<StudioFixPlan | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!wanted) return;
    let cancelled = false;
    getStudioFixPlan(productionId).then(
      (answer) => {
        if (cancelled) return;
        setPlan(answer);
        setFailed(false);
      },
      () => {
        if (!cancelled) setFailed(true);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [productionId, updatedAt, wanted]);
  return wanted ? { plan, failed } : { plan: null, failed: false };
}

/** Which shots are filmed again, why, what changes and what it costs, before anything is paid. */
export function FixPlan({ plan, failed }: { plan: StudioFixPlan | null; failed: boolean }) {
  if (!plan) {
    return failed ? (
      <p className="muted">The plan for the next run could not be loaded, so its price is not shown here.</p>
    ) : null;
  }
  const { shots } = plan;
  if (shots.length === 0) {
    return <p>No shot has to be filmed again. Carry on checks the clips that are there and cuts the film.</p>;
  }
  const notes = [...plan.between_shots, ...plan.film_notes];
  return (
    <section className="fix-plan" aria-label="Plan to fix the film">
      <h3>
        Carry on films {shots.length} {shots.length === 1 ? "shot" : "shots"}, for about {usd(plan.total_usd)}
      </h3>
      {plan.summary && <p>{plan.summary}</p>}
      <ul aria-label="Shots to film">
        {shots.map((shot) => (
          <PlannedShot key={shot.shot_id} shot={shot} />
        ))}
      </ul>
      {notes.length > 0 && (
        <details>
          <summary>What the reviewers saw in the whole draft</summary>
          <ul>
            {notes.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </details>
      )}
      <p className="muted">
        With the sound and the checks of each shot. A clip that fails again is filmed once more, which adds its price.
        {plan.left_usd !== null && ` ${usd(plan.left_usd)} is left under the cap.`}
      </p>
    </section>
  );
}

function PlannedShot({ shot }: { shot: StudioPlannedShot }) {
  return (
    <li>
      <strong>Shot {shot.shot_id}</strong>, about {usd(shot.usd)}. {REASONS[shot.reason] ?? ""}
      {shot.issues.length > 0 && <> Found: {shot.issues.join("; ")}.</>}
      {shot.fix && (
        <details>
          <summary>What the new take is told</summary>
          {shot.fix}
        </details>
      )}
    </li>
  );
}
