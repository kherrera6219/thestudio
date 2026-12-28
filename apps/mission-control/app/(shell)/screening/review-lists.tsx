import { StatusBadge } from "../../components/status";
import type { StudioActs, StudioMasters } from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";

/** A feature's acts, each screened on its own before the film. */
export function ActScreenings({ acts }: { acts: StudioActs["acts"] }) {
  return (
    <ul className="card-list" aria-label="Act screenings">
      {acts.map((act) => (
        <li key={act.act} className="info-card">
          <div className="panel-title-row">
            <h3>
              Act {act.act}
              {act.title ? `: ${act.title}` : ""}
            </h3>
            <StatusBadge
              tone={act.decision === "approved" ? "healthy" : act.decision === "changes" ? "warning" : "info"}
            >
              {act.decision === "approved" ? "Approved" : act.decision === "changes" ? "Sent back" : "To screen"}
            </StatusBadge>
          </div>
          {act.notes && <p>{act.notes}</p>}
        </li>
      ))}
    </ul>
  );
}

/** Every decision on this production's cuts, newest first. */
export function ReviewHistory({ reviews }: { reviews: StudioMasters["reviews"] }) {
  return (
    <ul className="card-list" aria-label="Review history">
      {[...reviews].reverse().map((review, index) => (
        <li key={review.at ?? `undated-${index}`} className="info-card">
          <div className="panel-title-row">
            <h3>{review.decision === "approve" ? "Approved" : "Sent back"}</h3>
            <span className="muted">{formatDateTime(review.at ?? "")}</span>
          </div>
          {review.notes && <p>{review.notes}</p>}
        </li>
      ))}
    </ul>
  );
}
