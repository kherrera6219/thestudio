import { SystemMessage } from "../../components/status";
import type { StudioFinalReview } from "../../lib/api-client";

/** What the crew thought of this cut before the client saw it. */
export function StudioNotes({ review }: { review: StudioFinalReview }) {
  return (
    <section aria-label="Studio notes">
      <h3>Studio notes</h3>
      {review.status !== "reviewed" && (
        <p className="muted">
          The crew did not review this cut
          {review.reason ? `: ${review.reason}` : ""}.
        </p>
      )}
      {review.legal && !review.legal.clear && (
        <SystemMessage
          tone="warning"
          title="Legal: do not publish this cut yet"
        >
          These have to go first. Change the clip, or film it new.
          <ul>
            {review.legal.flags.map((flag) => (
              <li key={`${flag.name}-${flag.reason}`}>
                {flag.name}
                {flag.reason ? `: ${flag.reason}` : ""}
              </li>
            ))}
          </ul>
        </SystemMessage>
      )}
      {review.legal?.clear && (
        <p>Legal saw no logos, real people or known characters in this cut.</p>
      )}
      {review.status === "reviewed" && !review.legal && (
        <p className="muted">
          Legal did not look at the pictures of this cut. Check it for logos
          yourself.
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
