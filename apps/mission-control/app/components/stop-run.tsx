"use client";

import { useState } from "react";

import { ApiError, errorWords, stopStudioRun, type StudioRunningJob } from "../lib/api-client";
import { operatorRecoveryMessage } from "../lib/operator-auth-error";
import { useConfirm } from "./dialog-provider";
import { OperatorAuthErrorAction } from "./operator-auth-error-action";
import { SystemMessage } from "./status";

type Stopping = Partial<Pick<StudioRunningJob, "stop_requested_at" | "stop_now">> & { waiting_for?: number | null };

function waitingText({ stop_now: now, waiting_for: waiting }: Stopping): string {
  if (now) {
    return "Stopping now…";
  }
  return waiting
    ? `Stopping… Waiting for ${waiting === 1 ? "one job that was" : `${waiting} jobs that were`} already sent.`
    : "Stopping… Finishing the step that is running.";
}

const CHARGED = "Calls already sent may still be charged.";
// These are one or two calls long. Waiting for the answer would be waiting for the end.
const AT_ONCE = new Set(["producer", "rights", "notes"]);

// What the first press asks, by the kind of work that runs.
const QUESTIONS: Record<string, { title: string; message: string }> = {
  producer: { title: "Stop the Producer?", message: `Your message comes back to the box. ${CHARGED}` },
  rights: { title: "Stop the rights check?", message: `Nothing of it is kept. ${CHARGED}` },
  script: { title: "Stop writing?", message: `The unfinished script is not kept. ${CHARGED}` },
  notes: { title: "Stop reading your notes?", message: `Your notes are kept. ${CHARGED}` },
};
const RUN_QUESTION = {
  title: "Stop after the current clips?",
  message: "Finished clips are kept. Clips already sent may still be charged.",
};

/**
 * Stop what runs on a production. A second press gives up on the work that was already sent;
 * for a step of only a call or two the first one does.
 *
 * Render it only while something runs. It stays one button all along, so the keyboard
 * focus is never lost.
 */
export function StopRun({
  productionId,
  job,
  kind,
  onChange,
}: {
  productionId: string;
  /** What the server says is running; null while the page only knows that something does. */
  job: Partial<Stopping> | null;
  /** What runs, as the server names it. */
  kind?: string;
  onChange: () => unknown;
}) {
  const confirm = useConfirm();
  const [answer, setAnswer] = useState<Stopping | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const known = job?.stop_requested_at ? { stop_requested_at: job.stop_requested_at, stop_now: job.stop_now, waiting_for: job.waiting_for } : answer;
  // The page may not have asked the server again since the button was pressed.
  const stopping = known && { ...known, stop_now: known.stop_now || answer?.stop_now };

  async function press() {
    if (sending) {
      return;
    }
    const agreed = await confirm(
      stopping
        ? {
            title: "Stop now?",
            message:
              "Work that was already sent is given up. It is lost, and it counts at its estimated price.",
            confirmText: "Stop now",
            cancelText: "Keep waiting",
            dangerous: true,
          }
        : {
            ...(QUESTIONS[kind ?? ""] ?? RUN_QUESTION),
            confirmText: "Stop",
            cancelText: "Keep going",
          },
    );
    if (!agreed) {
      return;
    }
    setSending(true);
    setError(null);
    try {
      setAnswer(await stopStudioRun(productionId, stopping !== null || AT_ONCE.has(kind ?? "")));
    } catch (cause) {
      // 409: it ended by itself in the meantime, and the page shows how.
      if (!(cause instanceof ApiError && cause.statusCode === 409)) {
        setError(operatorRecoveryMessage(errorWords(cause, "It could not be stopped.")));
      }
    } finally {
      setSending(false);
    }
    await onChange();
  }

  return (
    <div className="stop-run">
      <p aria-live="polite" className="muted">
        {stopping ? waitingText(stopping) : ""}
      </p>
      {error && (
        <SystemMessage tone="critical" title="It could not be stopped">
          {error}
          <OperatorAuthErrorAction error={error} />
        </SystemMessage>
      )}
      {!stopping?.stop_now && (
        <div className="inline-actions">
          <button
            type="button"
            className={stopping ? "danger-button" : "secondary-button"}
            aria-disabled={sending}
            onClick={() => void press()}
          >
            {stopping ? "Stop now" : "Stop"}
          </button>
        </div>
      )}
    </div>
  );
}
