import { SystemMessage } from "../../components/status";
import type { StudioFinalReview } from "../../lib/api-client";

/** What the crew thought of this cut before the client saw it. */
export function StudioNotes({ review }: { review: StudioFinalReview }) {
  return (
    <section aria-label="Studio notes">
      <h3>Studio notes</h3>
      {review.status !== "reviewed" && (
        <p className="muted">
          The crew did not review this cut{review.reason ? `: ${review.reason}` : ""}.
        </p>
      )}
      {review.director && (
        <SystemMessage
          tone={review.director.verdict === "ready" ? "info" : "warning"}
          title={
            review.director.verdict === "ready"
              ? "Director: ready for you"
              : "Director: suggests changes"
          }
        >
          {review.director.summary}
          <ul>
            {review.director.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </SystemMessage>
      )}
      {review.mix && (
        <>
          <p>
            Mix Reviewer:{" "}
            {Object.entries(review.mix.scores)
              .map(([key, score]) => `${key.replace(/_/g, " ")} ${score}/10`)
              .join(", ")}
            {!review.mix.heard && " (picture only, the sound was not reviewed)"}
          </p>
          <ul>
            {review.mix.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
