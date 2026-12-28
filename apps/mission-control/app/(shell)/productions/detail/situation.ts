/** What a locked production waits for, worked out from its record and its last run. */
import type { StudioProductionDetail, StudioRunState } from "../../../lib/api-client";
import { artDecisions, capStop, missingReferences, orderRefusal } from "../../../lib/studio";

export function situationOf(production: StudioProductionDetail, run: StudioRunState | null, starting: boolean) {
  const running = run?.running === true || starting;
  // The run is known to have ended, rather than not looked at yet.
  const stopped = run !== null && !running;
  const inProduction = production.status === "in_production";
  const notesWaiting = inProduction && run?.notes_waiting === true;
  const waiting = inProduction && !running && !notesWaiting;
  return { running, stopped, notesWaiting, ...whatWaits(production, waiting, stopped) };
}

function whatWaits(production: StudioProductionDetail, waiting: boolean, stopped: boolean) {
  // The studio went away in the middle of the last run, so what earlier runs reported is old.
  const interrupted = (waiting && production.interrupted_run) || null;
  const stoppedRun = (waiting && production.stopped_run) || null;
  const deciding = waiting && !interrupted && !stoppedRun;
  const { pipeline } = production.metadata;
  return {
    interrupted,
    stoppedRun,
    waitingArt: deciding ? artDecisions(pipeline) : [],
    missing: deciding ? missingReferences(pipeline) : [],
    /** What the video service said when it accepted none of the orders. */
    refusal: deciding && stopped ? orderRefusal(pipeline) : null,
    /** Which cap stopped the shoot, if one did. */
    stoppedBy: deciding && stopped ? capStop(production) : null,
  };
}

export type Situation = ReturnType<typeof situationOf>;
