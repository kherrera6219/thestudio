"use client";

import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { Panel } from "../../components/panel";
import { EmptyState, SystemMessage } from "../../components/status";
import { StepProblem } from "../../components/step-problem";
import { studioAssetUrl, studioMasterLabel, type StudioMasters } from "../../lib/api-client";
import { firstCut } from "../../lib/studio";
import { ChangePlan } from "./change-plan";
import { CutPlayer } from "./cut-player";
import { OtherLanguages } from "./other-languages";
import { Publishing } from "./publishing";
import { ActScreenings, ReviewHistory } from "./review-lists";
import { StudioNotes } from "./studio-notes";
import { TimelineEditor } from "./timeline-editor";
import { useScreening, type Screening } from "./use-screening";

/** The film is whole, so it can be given its title. */
const FINISHED = new Set(["in_review", "delivered"]);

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
}: {
  productionId: string;
  title: string;
  /** A decision or a new cut may have moved the production to another status. */
  onStatusChange: () => Promise<void>;
}) {
  const screening = useScreening(productionId, onStatusChange);
  const { masters, acts, changes, error, planning } = screening;
  if (!masters) {
    return error ? (
      <SystemMessage tone="critical" title="The cut could not be loaded">
        {error}
        <OperatorAuthErrorAction error={error} />
      </SystemMessage>
    ) : null;
  }

  const newest = firstCut(masters.masters)?.asset_id;
  return (
    <>
      <Panel title="Cut">
        {masters.masters.length === 0 ? (
          <EmptyState title="No cut rendered yet" compact>
            The cut appears here after the render step.
          </EmptyState>
        ) : (
          <Cuts productionId={productionId} title={title} screening={screening} masters={masters} />
        )}

        {acts && <ActScreenings acts={acts.acts} />}
        {actsToWatch(screening) && (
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
            disabled={screening.pending}
            onPlan={() => void screening.planChanges()}
            onAgree={(planId, items, newCap) => void screening.makeChanges(planId, items, newCap)}
            job={screening.job}
            onStop={screening.lookAtJob}
          />
        )}

        <Decision screening={screening} masters={masters} />

        {masters.reviews.length > 0 && <ReviewHistory reviews={masters.reviews} />}
      </Panel>
      {newest && (
        <WithTheCut
          key={newest}
          productionId={productionId}
          title={title}
          finished={FINISHED.has(masters.status)}
          onCut={screening.showNewCut}
        />
      )}
    </>
  );
}

/** What a person can do with the cut besides deciding on it. */
function WithTheCut({
  productionId,
  title,
  finished,
  onCut,
}: {
  productionId: string;
  title: string;
  finished: boolean;
  onCut: () => Promise<void>;
}) {
  return (
    <>
      {finished && <Publishing productionId={productionId} />}
      <TimelineEditor productionId={productionId} title={title} onCut={onCut} />
      <OtherLanguages productionId={productionId} title={title} onMade={onCut} />
    </>
  );
}

/** Whether acts have to be approved before the film that is on screen can be. */
function actsToWatch({ activeMaster, acts }: Screening): boolean {
  return !activeMaster?.metadata.act && (acts?.waiting_on.length ?? 0) > 0;
}

function Cuts({
  productionId,
  title,
  screening,
  masters,
}: {
  productionId: string;
  title: string;
  screening: Screening;
  masters: StudioMasters;
}) {
  const { activeMaster, plannedShots, chooseMaster } = screening;
  // Notes on an earlier render say nothing about this one.
  const finalReview =
    activeMaster && masters.final_review?.master_asset_id === activeMaster.asset_id ? masters.final_review : null;
  return (
    <>
      <div className="filter-tabs" role="group" aria-label="Versions of the cut">
        {masters.masters.map((master) => (
          <button
            key={master.asset_id}
            type="button"
            className={master === activeMaster ? "active" : ""}
            onClick={() => chooseMaster(master.asset_id)}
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
  );
}

/** What can be done with the cut now: decide on it, add a note, or neither. */
function stageOf({ changes, working, planning }: Screening, { status }: StudioMasters) {
  if (status === "in_review") return "deciding";
  if (working || planning) return "working";
  return status === "in_production" && changes !== null ? "noting" : "closed";
}

/** The notes, and what to do with them: add one, approve the cut or send it back. */
function Decision({ screening, masters }: { screening: Screening; masters: StudioMasters }) {
  const { activeMaster, notes, setNotes, error, problem, pending } = screening;
  const { planChanges, decide } = screening;
  const stage = stageOf(screening, masters);
  return (
    <>
      <label htmlFor="screening-notes">Notes for the studio</label>
      <textarea
        id="screening-notes"
        rows={4}
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
        placeholder="What should change? Name a shot or a time if you can, such as 0:12. Required to send the cut back."
        disabled={(stage !== "deciding" && stage !== "noting") || pending}
      />
      {!error && problem && <StepProblem problem={problem} />}
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
          <OperatorAuthErrorAction error={error} />
        </SystemMessage>
      )}
      {stage === "noting" ? (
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
        <DecisionButtons
          act={activeMaster?.metadata.act?.number}
          disabled={stage !== "deciding" || pending}
          approvable={masters.masters.length > 0 && !actsToWatch(screening)}
          onDecide={(decision) => void decide(decision)}
        />
      )}
      {stage === "closed" && (
        <p className="muted">Decisions open when the production is in review.</p>
      )}
    </>
  );
}

function DecisionButtons({
  act,
  disabled,
  approvable,
  onDecide,
}: {
  /** The act that is on screen; undefined for the whole film. */
  act: number | undefined;
  disabled: boolean;
  approvable: boolean;
  onDecide: (decision: "approve" | "changes") => void;
}) {
  return (
    <div className="inline-actions">
      <button
        type="button"
        className="primary-button"
        disabled={disabled || !approvable}
        onClick={() => onDecide("approve")}
      >
        {act ? `Approve act ${act}` : "Approve"}
      </button>
      <button type="button" className="secondary-button" disabled={disabled} onClick={() => onDecide("changes")}>
        {act ? `Send act ${act} back` : "Send back with notes"}
      </button>
    </div>
  );
}
