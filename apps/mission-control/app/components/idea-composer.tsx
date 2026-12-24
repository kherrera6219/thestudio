"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { createStudioProduction } from "../lib/api-client";
import { operatorRecoveryMessage } from "../lib/operator-auth-error";
import { keepIdea, workingTitle } from "../lib/producer";
import { OperatorAuthErrorAction } from "./operator-auth-error-action";
import { SystemMessage } from "./status";

const STARTERS = [
  "A paper boat crosses a rainy city to reach the sea",
  "Explain in 90 seconds why the sky turns red at sunset",
  "A calm ad for a coffee brand we invent together",
];

/** Where every production starts: say the idea, and the Producer takes it from there. */
export function IdeaComposer() {
  const router = useRouter();
  const [idea, setIdea] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    const text = idea.trim();
    if (!text || creating) {
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const created = await createStudioProduction(workingTitle(text));
      keepIdea(created.production_id, text);
      router.push(`/productions/detail?id=${encodeURIComponent(created.production_id)}`);
    } catch (createError) {
      setError(
        operatorRecoveryMessage(createError instanceof Error ? createError.message : "Unable to start the production."),
      );
      setCreating(false);
    }
  }

  return (
    <section className="panel idea-composer" aria-labelledby="idea-title">
      <h2 id="idea-title">
        <label htmlFor="new-production-idea">What do you want to make?</label>
      </h2>
      <p className="muted">
        Tell the Producer in your own words. You talk it through, agree on a budget, and nothing is spent on video until
        you say so.
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void start();
        }}
      >
        <textarea
          id="new-production-idea"
          value={idea}
          onChange={(event) => setIdea(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void start();
            }
          }}
          rows={3}
          maxLength={4000}
          placeholder="A short film about..."
        />
        <div className="idea-composer-row">
          <div className="starter-list" role="group" aria-label="Ideas to start from">
            {STARTERS.map((starter) => (
              <button key={starter} type="button" className="starter" onClick={() => setIdea(starter)}>
                {starter}
              </button>
            ))}
          </div>
          <button type="submit" className="primary-button" disabled={creating || !idea.trim()}>
            {creating ? "Starting..." : "Start with the Producer"}
          </button>
        </div>
      </form>
      {error && (
        <SystemMessage tone="critical" title="The production could not be started">
          {error}
          <OperatorAuthErrorAction error={error} />
        </SystemMessage>
      )}
    </section>
  );
}
