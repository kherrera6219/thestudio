"use client";

import { useEffect, useState } from "react";

import { getStudioFixPlan, type StudioFixPlan, type StudioPlannedShot } from "../../../lib/api-client";
import { usd } from "../../../lib/studio";
import { ClipChoice, LeftOut } from "./clip-choice";
import { RetakeReason } from "./retake-reason";

const REASONS: Record<StudioPlannedShot["reason"], string> = {
  review: "The quality check sent it back.",
  client: "You asked for a new take.",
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
export function FixPlan({
  plan,
  failed,
  disabled,
  onChange,
}: {
  plan: StudioFixPlan | null;
  failed: boolean;
  disabled: boolean;
  /** The client chose something: look at the production again. */
  onChange: () => unknown;
}) {
  if (!plan) {
    return failed ? (
      <p className="muted">The plan for the next run could not be loaded, so its price is not shown here.</p>
    ) : null;
  }
  const { shots, production_id: productionId } = plan;
  const leftOut = <LeftOut productionId={productionId} shots={plan.left_out} disabled={disabled} onChange={onChange} />;
  if (shots.length === 0) {
    return (
      <>
        <p>No shot has to be filmed again. Carry on checks the clips that are there and cuts the film.</p>
        {leftOut}
      </>
    );
  }
  const notes = [...plan.between_shots, ...plan.film_notes];
  return (
    <section className="fix-plan" aria-label="Plan to fix the film">
      <h2>
        Carry on films {shots.length} {shots.length === 1 ? "shot" : "shots"}, for about {usd(plan.total_usd)}
      </h2>
      {plan.summary && <p>{plan.summary}</p>}
      <ul aria-label="Shots to film">
        {shots.map((shot) => (
          <li key={`${shot.shot_id} ${shot.note}`}>
            <PlannedShot shot={shot} />
            <ClipChoice productionId={productionId} shot={shot} disabled={disabled} onChange={onChange} />
          </li>
        ))}
      </ul>
      {leftOut}
      {plan.compare_problem && (
        <p className="muted">
          The reviewers could not compare their notes on the whole draft: {plan.compare_problem}. Each fix comes from
          the reviewer of that clip alone.
        </p>
      )}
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
        This includes the sound and the checks of each shot{othersIn(plan)}. A clip that fails again is made once more,
        which adds its price. If most of them fail, the studio stops and shows you why first.
        {plan.left_usd !== null && ` ${usd(plan.left_usd)} is left under the cap.`}
      </p>
    </section>
  );
}

function othersIn({ reviews_usd: reviews, finishing_usd: after }: StudioFixPlan): string {
  return [
    reviews > 0 ? `, ${usd(reviews)} for the reviewers to watch the draft together` : "",
    after > 0 ? `, and ${usd(after)} to finish the film` : "",
  ].join("");
}

function PlannedShot({ shot }: { shot: StudioPlannedShot }) {
  return (
    <>
      <strong>Shot {shot.shot_id}</strong>, about {usd(shot.usd)}. {REASONS[shot.reason] ?? ""}
      <RetakeReason
        why={shot.why}
        wrong={shot.issues}
        fix={shot.fix}
        keep={shot.keep}
        method={shot.has_clip ? shot.method : undefined}
      />
    </>
  );
}
