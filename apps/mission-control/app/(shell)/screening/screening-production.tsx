"use client";

import { useCallback, useEffect, useState } from "react";

import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { Panel } from "../../components/panel";
import { EmptyState, SystemMessage } from "../../components/status";
import { StepProblem } from "../../components/step-problem";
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
  studioAssetUrl,
  type StudioChanges,
  studioMasterLabel,
  type StudioMasters,
  type StudioRunningJob,
  type StudioShot,
} from "../../lib/api-client";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";
import { firstCut } from "../../lib/studio";
import { IDLE_POLL_MS, STEP_POLL_MS, useWatch } from "../../lib/use-watch";
import { ChangePlan } from "./change-plan";
import { CutPlayer } from "./cut-player";
import { ActScreenings, ReviewHistory } from "./review-lists";
import { StudioNotes } from "./studio-notes";

const CHANGES_POLL_MS = 5_000;

function errorText(cause: unknown, fallback: string): string {
  return errorWords(cause, fallback);
}

type ScreeningProductionProps = {
  productionId: string;
  title: string;
  /** A decision or a new cut may have moved the production to another status. */
  onStatusChange: () => Promise<void>;
};

/**
 * One production in the screening room: its cuts, the notes, and the decision.
 *
 * Render it with the production's id as `key`. Every answer then belongs to the component
 * that asked, so one that arrives after another production was opened cannot land there.
 */
export function ScreeningProduction({
  productionId,
  title,
  onStatusChange,
}: ScreeningProductionProps) {
  const [masters, setMasters] = useState<StudioMasters | null>(null);
  const [activeMasterId, setActiveMasterId] = useState<string | null>(null);
  const [plannedShots, setPlannedShots] = useState<StudioShot[]>([]);
  // Features: each act is screened on its own before the film.
  const [acts, setActs] = useState<StudioActs | null>(null);
  // What the notes on a cut that was sent back change, and what that costs.
  const [changes, setChanges] = useState<StudioChanges | null>(null);
  const [job, setJob] = useState<StudioRunningJob | null>(null);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  // The notes are on their way to the Director; from then on the studio says that they are read.
  const [asking, setAsking] = useState(false);
  const planning = asking || changes?.busy === "notes";
  const problem = planning ? null : (changes?.step_problem ?? null);

  // A note that was not saved before its reading broke off goes back in the box.
  const [returned, setReturned] = useState<string | null>(null);
  if (problem && problem.at !== returned) {
    setReturned(problem.at);
    if (!changes?.open_notes.some((note) => note.notes === problem.asked.text)) {
      setNotes((current) => current || problem.asked.text);
    }
  }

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
      .catch(ifOpen((cause: unknown) => setError(errorText(cause, "Unable to load masters."))));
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

  function showChangesError(cause: unknown) {
    setError(operatorRecoveryMessage(errorText(cause, "Unable to work out the changes.")));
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
      setError(operatorRecoveryMessage(errorText(reviewError, "Unable to save the decision.")));
    } finally {
      setPending(false);
    }
  }

  if (!masters) {
    return error ? (
      <SystemMessage tone="critical" title="The cut could not be loaded">
        {error}
        <OperatorAuthErrorAction error={error} />
      </SystemMessage>
    ) : null;
  }

  const activeMaster = masters.masters.find((m) => m.asset_id === activeMasterId) ?? null;
  const inReview = masters.status === "in_review";
  // Notes on an earlier render say nothing about this one.
  const finalReview = masters.final_review?.master_asset_id === activeMasterId ? masters.final_review : null;
  const canAddNote = masters.status === "in_production" && changes !== null && !working && !planning;
  const activeAct = activeMaster?.metadata.act ?? null;
  const actsWaiting = !activeAct && (acts?.waiting_on.length ?? 0) > 0;

  return (
    <Panel title="Cut">
      {masters.masters.length === 0 ? (
        <EmptyState title="No cut rendered yet" compact>
          The cut appears here after the render step.
        </EmptyState>
      ) : (
        <>
          <div className="filter-tabs" role="group" aria-label="Versions of the cut">
            {masters.masters.map((master) => (
              <button
                key={master.asset_id}
                type="button"
                className={master.asset_id === activeMasterId ? "active" : ""}
                onClick={() => setActiveMasterId(master.asset_id)}
              >
                {studioMasterLabel(master)}
              </button>
            ))}
          </div>
          {activeMaster && (
            <CutPlayer
              key={activeMaster.asset_id}
              productionId={productionId}
              title={title}
              master={activeMaster}
              plannedShots={plannedShots}
              chapterIssues={masters.render?.chapter_issues ?? []}
            />
          )}
          {finalReview && <StudioNotes review={finalReview} />}
          {masters.thumbnail && (
            <figure className="screening-thumbnail">
              {/* The asset route is behind operator auth and already serves a sized
                  thumbnail, so next/image optimization adds nothing here. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={studioAssetUrl(productionId, masters.thumbnail.asset_id)}
                alt="Episode thumbnail"
                style={{ maxWidth: 320, borderRadius: 4 }}
              />
              <figcaption className="muted">
                Thumbnail
                {masters.thumbnail.metadata?.source === "storyboard" ? " (storyboard frame)" : ""}
              </figcaption>
            </figure>
          )}
        </>
      )}

      {acts && <ActScreenings acts={acts.acts} />}
      {actsWaiting && (
        <p className="muted">
          Screen each act from its tab first. The film can be approved once acts{" "}
          {acts?.waiting_on.join(", ")} are approved.
        </p>
      )}

      {changes && changes.status === "in_production" && (
        <ChangePlan
          key={changes.plan?.id ?? "none"}
          productionId={productionId}
          changes={changes}
          planning={planning}
          disabled={pending}
          onPlan={() => void planChanges()}
          onAgree={(planId, items, newCap) => void makeChanges(planId, items, newCap)}
          job={job}
          onStop={lookAtJob}
        />
      )}

      <label htmlFor="screening-notes">Notes for the studio</label>
      <textarea
        id="screening-notes"
        rows={4}
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
        placeholder="What should change? Name a shot or a time if you can, such as 0:12. Required to send the cut back."
        disabled={!(inReview || canAddNote) || pending}
      />
      {!error && problem && <StepProblem problem={problem} />}
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
          <OperatorAuthErrorAction error={error} />
        </SystemMessage>
      )}
      {canAddNote ? (
        <div className="inline-actions">
          <button
            type="button"
            className="secondary-button"
            disabled={pending || !notes.trim()}
            onClick={() => void planChanges(notes.trim())}
          >
            Add this note
          </button>
        </div>
      ) : (
        <div className="inline-actions">
          <button
            type="button"
            className="primary-button"
            disabled={!inReview || pending || masters.masters.length === 0 || actsWaiting}
            onClick={() => void decide("approve")}
          >
            {activeAct ? `Approve act ${activeAct.number}` : "Approve"}
          </button>
          <button
            type="button"
            className="secondary-button"
            disabled={!inReview || pending}
            onClick={() => void decide("changes")}
          >
            {activeAct ? `Send act ${activeAct.number} back` : "Send back with notes"}
          </button>
        </div>
      )}
      {!inReview && !canAddNote && !working && !planning && (
        <p className="muted">Decisions open when the production is in review.</p>
      )}

      {masters.reviews.length > 0 && <ReviewHistory reviews={masters.reviews} />}
    </Panel>
  );
}
