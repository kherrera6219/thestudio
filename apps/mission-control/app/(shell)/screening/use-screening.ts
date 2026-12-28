import { useCallback, useEffect, useState } from "react";

import {
  applyStudioChanges,
  approveStudioEstimate,
  errorWords,
  getStudioActs,
  getStudioChanges,
  getStudioMasters,
  getStudioProduction,
  planStudioChanges,
  reviewStudioAct,
  reviewStudioProduction,
  type StudioActs,
  type StudioChanges,
  type StudioMasters,
  type StudioRunningJob,
  type StudioShot,
} from "../../lib/api-client";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";
import { firstCut } from "../../lib/studio";
import { IDLE_POLL_MS, STEP_POLL_MS, useWatch } from "../../lib/use-watch";

const CHANGES_POLL_MS = 5_000;

/** What is typed. A note that was not saved before its reading broke off goes back in the box. */
function useNotes(changes: StudioChanges | null, planning: boolean) {
  const [notes, setNotes] = useState("");
  const problem = planning ? null : (changes?.step_problem ?? null);
  const [returned, setReturned] = useState<string | null>(null);
  if (problem && problem.at !== returned) {
    setReturned(problem.at);
    if (!changes?.open_notes.some((note) => note.notes === problem.asked.text)) {
      setNotes((current) => current || problem.asked.text);
    }
  }
  return { notes, setNotes, problem };
}

/**
 * One production in the screening room: what there is to watch, and what a decision does.
 * `onStatusChange` hears that a decision or a new cut may have moved it to another status.
 */
export function useScreening(productionId: string, onStatusChange: () => Promise<void>) {
  const [masters, setMasters] = useState<StudioMasters | null>(null);
  const [activeMasterId, setActiveMasterId] = useState<string | null>(null);
  const [plannedShots, setPlannedShots] = useState<StudioShot[]>([]);
  // Features: each act is screened on its own before the film.
  const [acts, setActs] = useState<StudioActs | null>(null);
  // What the notes on a cut that was sent back change, and what that costs.
  const [changes, setChanges] = useState<StudioChanges | null>(null);
  const [job, setJob] = useState<StudioRunningJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  // The notes are on their way to the Director; from then on the studio says that they are read.
  const [asking, setAsking] = useState(false);
  const planning = asking || changes?.busy === "notes";
  const { notes, setNotes, problem } = useNotes(changes, planning);

  useEffect(() => {
    let cancelled = false;
    const ifOpen =
      <T,>(use: (value: T) => void) =>
      (value: T) => {
        if (!cancelled) {
          use(value);
        }
      };
    getStudioProduction(productionId)
      .then(
        ifOpen((detail) => {
          setPlannedShots(detail.scenes.flatMap((scene) => scene.shots));
          setJob(detail.running_job ?? null);
        }),
      )
      .catch(() => undefined);
    getStudioActs(productionId)
      .then(ifOpen((payload) => setActs(payload.acts.length > 0 ? payload : null)))
      .catch(() => undefined);
    getStudioMasters(productionId)
      .then(
        ifOpen((payload) => {
          setMasters(payload);
          setActiveMasterId(firstCut(payload.masters)?.asset_id ?? null);
        }),
      )
      .catch(ifOpen((cause: unknown) => setError(errorWords(cause, "Unable to load masters."))));
    return () => {
      cancelled = true;
    };
  }, [productionId]);

  useEffect(() => {
    let cancelled = false;
    getStudioChanges(productionId)
      .then((payload) => {
        if (!cancelled) {
          setChanges(payload);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [productionId]);

  const lookAtJob = useCallback(async () => {
    try {
      setJob((await getStudioProduction(productionId)).running_job ?? null);
    } catch {
      // The next look at the changes asks again.
    }
  }, [productionId]);

  // While the studio works on the changes, watch for the new cut.
  const working = changes?.status === "in_production" && changes.busy !== null;
  const reading = working && changes.busy === "notes";
  useEffect(() => {
    if (!working) {
      return;
    }
    let cancelled = false;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const latest = await getStudioChanges(productionId);
          if (cancelled) {
            return;
          }
          if (latest.busy) {
            await lookAtJob();
            return;
          }
          setJob(null);
          const refreshed = await getStudioMasters(productionId);
          if (cancelled) {
            return;
          }
          setChanges(latest);
          setMasters(refreshed);
          setActiveMasterId(firstCut(refreshed.masters)?.asset_id ?? null);
          await onStatusChange();
        } catch {
          // A missed poll is retried on the next tick.
        }
      })();
    }, reading ? STEP_POLL_MS : CHANGES_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [productionId, working, reading, onStatusChange, lookAtJob]);

  // Work may also be started, and a decision made, in another window.
  useWatch(async () => {
    if (working || asking || pending || !masters) {
      return;
    }
    try {
      const latest = await getStudioChanges(productionId);
      if (latest.busy) {
        await lookAtJob();
      }
      setChanges(latest);
      if (latest.status !== masters.status) {
        setMasters(await getStudioMasters(productionId));
      }
    } catch {
      // The next look asks again.
    }
  }, IDLE_POLL_MS);

  const activeMaster = masters?.masters.find((master) => master.asset_id === activeMasterId) ?? null;
  const activeAct = activeMaster?.metadata.act ?? null;

  function showChangesError(cause: unknown) {
    setError(operatorRecoveryMessage(errorWords(cause, "Unable to work out the changes.")));
  }

  /** Have the Director read the open notes. The notes are saved whatever happens here. */
  async function planChanges(note = "") {
    setAsking(true);
    setError(null);
    try {
      await planStudioChanges(productionId, note);
      if (note) {
        setNotes("");
      }
    } catch (planError) {
      showChangesError(planError);
    } finally {
      const latest = await getStudioChanges(productionId).catch(() => null);
      if (latest?.busy) {
        await lookAtJob();
      }
      setChanges((current) => latest ?? current);
      setAsking(false);
    }
  }

  async function makeChanges(planId: string, items: string[], newCap: number | null) {
    setPending(true);
    setError(null);
    try {
      if (newCap !== null) {
        // Raising the cap stands even if the changes are refused, so check the plan first.
        const current = await getStudioChanges(productionId);
        if (current.plan?.id !== planId) {
          throw new Error("These changes are out of date. Look at the current ones and agree again.");
        }
        await approveStudioEstimate(productionId, newCap);
      }
      await applyStudioChanges(productionId, planId, items);
    } catch (applyError) {
      showChangesError(applyError);
    } finally {
      setChanges(await getStudioChanges(productionId).catch(() => null));
      setPending(false);
    }
  }

  async function decide(decision: "approve" | "changes") {
    if (decision === "changes" && !notes.trim()) {
      setError("Write a note so the studio knows what to change.");
      return;
    }
    setPending(true);
    setError(null);
    try {
      if (activeAct) {
        await reviewStudioAct(productionId, activeAct.number, decision, notes.trim());
      } else {
        await reviewStudioProduction(productionId, decision, notes.trim(), activeMasterId ?? undefined);
      }
      setNotes("");
      setMasters(await getStudioMasters(productionId));
      const refreshedActs = await getStudioActs(productionId).catch(() => null);
      setActs(refreshedActs && refreshedActs.acts.length > 0 ? refreshedActs : null);
      await onStatusChange();
      if (decision === "changes") {
        void planChanges();
      }
    } catch (reviewError) {
      setError(operatorRecoveryMessage(errorWords(reviewError, "Unable to save the decision.")));
    } finally {
      setPending(false);
    }
  }

  /** The film was cut again by hand: show the new cut. */
  const showNewCut = useCallback(async () => {
    const refreshed = await getStudioMasters(productionId);
    setMasters(refreshed);
    setActiveMasterId(firstCut(refreshed.masters)?.asset_id ?? null);
    await onStatusChange();
  }, [productionId, onStatusChange]);

  return {
    masters,
    showNewCut,
    activeMaster,
    chooseMaster: setActiveMasterId,
    plannedShots,
    acts,
    changes,
    job,
    lookAtJob,
    notes,
    setNotes,
    error,
    problem,
    pending,
    planning,
    working,
    planChanges,
    makeChanges,
    decide,
  };
}

export type Screening = ReturnType<typeof useScreening>;
