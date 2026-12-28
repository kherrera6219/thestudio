import type { StudioStepProblem } from "../lib/api-client";
import { operatorRecoveryMessage } from "../lib/operator-auth-error";
import { withReference } from "../lib/reference";
import { OperatorAuthErrorAction } from "./operator-auth-error-action";
import { SystemMessage } from "./status";

const STOPPED: Record<string, string> = {
  producer: "The Producer stopped, as you asked. Send your message again when you are ready.",
  rights: "The rights check was not finished. Run it again when you are ready.",
  script: "The unfinished script was not kept. Write it again when you are ready.",
  storyboard: "The pictures that were drawn are kept. Draw the rest when you are ready.",
  shot: "The change was not kept. Save it again when you are ready.",
  picture: "The picture was not added. Add it again when you are ready.",
  language: "The translation was not finished. What is done is kept.",
  publishing: "The suggestions were not finished. Ask again when you are ready.",
  repair: "The clip was not changed. Try again when you are ready.",
  notes: "Your notes were not read to the end. Carry on when you are ready.",
};

const FAILED: Record<string, string> = {
  producer: "The Producer did not get that",
  notes: "Your notes could not be read",
  picture: "The picture could not be added",
  language: "The other language could not be made",
  publishing: "The titles and hashtags could not be suggested",
  repair: "The clip could not be changed",
  draft: "The draft could not be made",
};

/** How the last slow step broke off, also for a person who was away when it did. */
export function StepProblem({ problem }: { problem: StudioStepProblem }) {
  if (problem.how === "stopped") {
    return (
      <SystemMessage tone="info" title="Stopped">
        {STOPPED[problem.kind] ?? "Start it again when you are ready."}
      </SystemMessage>
    );
  }
  if (problem.how === "interrupted") {
    return (
      <SystemMessage tone="warning" title="That step was interrupted">
        {withReference(
          `It broke off before it was done${problem.error ? ` (${problem.error})` : ""}. Try it again.`,
          problem.request_id,
        )}
      </SystemMessage>
    );
  }
  const error = operatorRecoveryMessage(withReference(problem.error, problem.request_id));
  return (
    <SystemMessage tone="critical" title={FAILED[problem.kind] ?? "That step did not finish"}>
      {error}
      <OperatorAuthErrorAction error={error} />
    </SystemMessage>
  );
}
