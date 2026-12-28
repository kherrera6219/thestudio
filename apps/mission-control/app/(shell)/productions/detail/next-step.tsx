"use client";

import { useEffect, useRef } from "react";

import type { StudioProductionDetail } from "../../../lib/api-client";
import { suggestedCap } from "../../../lib/producer";
import { usd } from "../../../lib/studio";
import { ProducerMessage } from "./producer-chat";

/** Keeps the button in sight: a new step scrolls the conversation down to it, a refresh does not. */
function Step({ name, children }: { name: string; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const log = ref.current?.closest(".chat-log");
    if (log) {
      log.scrollTop = log.scrollHeight;
    }
  }, [name]);
  return (
    <div ref={ref} className="next-step">
      <ProducerMessage>{children}</ProducerMessage>
    </div>
  );
}

function LockStep({
  suggested,
  busy,
  cap,
  onLock,
}: {
  suggested: number | null;
  busy: string | null;
  cap: string;
  onLock: (capUsd: number, note: string) => void;
}) {
  const typed = Number(cap);
  const capUsd = cap.trim() !== "" && typed >= 0 ? typed : suggested;
  return (
    <Step name="lock">
      <p>
        The brief is clear.{" "}
        {capUsd === null
          ? "Set a spend cap under Budget in the brief and lock it there. "
          : `I stop and ask you before we spend more than ${usd(capUsd)}. You can change that under Budget in the brief. `}
        After that the brief can&apos;t be changed, and the writers can start on the script.
      </p>
      {capUsd !== null && (
        <button type="button" className="primary-button" disabled={busy !== null} onClick={() => onLock(capUsd, "")}>
          {busy === "lock" ? "Locking..." : `Next: lock it with a ${usd(capUsd)} cap`}
        </button>
      )}
    </Step>
  );
}

/** What to press once the brief is complete, said where the person is reading: in the conversation. */
export function NextStep({
  production,
  busy,
  cap,
  onRights,
  onLock,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  /** The cap typed beside the brief, or "". */
  cap: string;
  onRights: () => void;
  onLock: (capUsd: number, note: string) => void;
}) {
  const { chat = [], questions = [], issues = [], estimate } = production.metadata.producer ?? {};
  if (chat.length === 0 || questions.length > 0) {
    return null;
  }
  if (issues.length > 0) {
    return (
      <Step name="open">
        <p>We are nearly there. Before we go on, tell me about this:</p>
        <ul>
          {issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      </Step>
    );
  }
  const rights = production.metadata.rights_review as { clear?: boolean } | null | undefined;
  if (!rights) {
    return (
      <Step name="check">
        <p>
          The brief is ready. Next I check it for real people, brands and copyrighted work. Then you set the budget, and the
          writers start. Nothing is filmed before you have read the script.
        </p>
        <button type="button" className="primary-button" disabled={busy !== null} onClick={onRights}>
          {busy === "rights" ? "Checking the brief..." : "Next: check the brief"}
        </button>
      </Step>
    );
  }
  if (!rights.clear) {
    return (
      <Step name="flagged">
        <p>
          The check found something in the brief. Tell me what to change, or write a sign-off note under Budget in the brief
          and lock it there.
        </p>
      </Step>
    );
  }
  return <LockStep suggested={suggestedCap(estimate?.total_usd)} busy={busy} cap={cap} onLock={onLock} />;
}
