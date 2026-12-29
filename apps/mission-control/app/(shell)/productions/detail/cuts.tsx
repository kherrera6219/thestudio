"use client";

import { Panel } from "../../../components/panel";
import type { StudioAsset, StudioProductionDetail } from "../../../lib/api-client";

type Cut = NonNullable<NonNullable<StudioProductionDetail["metadata"]["flow"]>["cuts"]>[number];

/** What the Flow Master found where one shot ends and the next one starts. */
export function Cuts({ production, takes }: { production: StudioProductionDetail; takes: StudioAsset[] }) {
  const flow = production.metadata.flow;
  const cuts = flow?.cuts ?? [];
  if (!flow || (cuts.length === 0 && flow.status !== "not_checked")) {
    return null;
  }
  const changed = cuts.filter((cut) => cut.verdict !== "flows");
  const smooth = cuts.length - changed.length;
  const behind = takes.some(
    (take) => take.shot_id && take.uri.startsWith("s3://") && take.created_at > (flow.at ?? ""),
  );
  return (
    <Panel title="How the shots join" description="The Flow Master looked at every cut in the film.">
      {smooth > 0 && (
        <p>
          {changed.length === 0
            ? "All shots run together."
            : `Run together without a change: ${smooth} of ${cuts.length} cuts.`}
        </p>
      )}
      {changed.length > 0 && (
        <ul aria-label="Cuts that needed something">
          {changed.map((cut) => (
            <li key={`${cut.before} ${cut.after}`}>
              <strong>
                From shot {cut.before} to {cut.after}
              </strong>
              : {cut.why} <span className="muted">{done(cut)}</span>
            </li>
          ))}
        </ul>
      )}
      {flow.status === "not_checked" && <p className="muted">Not every cut was looked at: {flow.reason}.</p>}
      {behind && <p className="muted">There are newer clips. Their cuts are looked at when you carry on.</p>}
    </Panel>
  );
}

function done(cut: Cut): string {
  if (cut.verdict === "trim") {
    const parts = [
      cut.end_earlier_s > 0 ? `shot ${cut.before} ends ${cut.end_earlier_s} s earlier` : "",
      cut.start_later_s > 0 ? `shot ${cut.after} starts ${cut.start_later_s} s later` : "",
    ].filter(Boolean);
    return `Trimmed for free: ${parts.join(" and ")}.`;
  }
  if (cut.verdict === "soften") {
    return cut.join === "black" ? "Softened for free: it goes through black." : "Softened for free with a fade.";
  }
  return cut.shot ? `Shot ${cut.shot} needs a new take. You decide about it in the plan to fix the film.` : "";
}
