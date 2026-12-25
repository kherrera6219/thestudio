"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { OperatorAuthErrorAction } from "../../components/operator-auth-error-action";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { EmptyState, StatusBadge, SystemMessage } from "../../components/status";
import { VideoActions } from "../../components/video-actions";
import {
  chapterTimestamp,
  applyStudioChanges,
  approveStudioEstimate,
  getStudioActs,
  getStudioChanges,
  getStudioMasters,
  getStudioProduction,
  listStudioProductions,
  planStudioChanges,
  reviewStudioAct,
  reviewStudioProduction,
  studioAssetUrl,
  studioMasterLabel,
  studioProvenanceUrl,
  type StudioActs,
  type StudioChanges,
  type StudioMasters,
  type StudioProduction,
  type StudioShot,
} from "../../lib/api-client";
import { formatDateTime } from "../../lib/format";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";
import { firstCut, masterShots, productionStatusLabel, productionStatusTone, timelineSegments } from "../../lib/studio";
import { useLoadData } from "../../lib/use-load-data";
import { ChangePlan } from "./change-plan";

const CHANGES_POLL_MS = 5_000;
const SCREENING_STATUSES = ["in_review", "in_production", "delivered"] as const;

export default function ScreeningPage() {
  const [productions, setProductions] = useState<StudioProduction[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [masters, setMasters] = useState<StudioMasters | null>(null);
  const [activeMasterId, setActiveMasterId] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [plannedShots, setPlannedShots] = useState<StudioShot[]>([]);
  // Features (build-out PR 13): each act is screened on its own before the film.
  const [acts, setActs] = useState<StudioActs | null>(null);
  // What the notes on a cut that was sent back change, and what that costs.
  const [changes, setChanges] = useState<StudioChanges | null>(null);
  const [planningId, setPlanningId] = useState<string | null>(null);
  const planning = planningId !== null && planningId === selectedId;
  const playerRef = useRef<HTMLVideoElement | null>(null);

  const loadProductions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const lists = await Promise.all(SCREENING_STATUSES.map((status) => listStudioProductions(status)));
      const all = lists.flat().sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
      setProductions(all);
      setSelectedId((current) => current ?? all.find((p) => p.status === "in_review")?.production_id ?? null);
    } catch (loadError) {
      setError(loadError instanceof Error ? loadError.message : "Unable to load productions.");
      setProductions([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useLoadData(loadProductions);

  // Clear the previous production's results as soon as the selection changes
  // (during render, so they never paint next to the new selection).
  const [shownId, setShownId] = useState(selectedId);
  if (selectedId !== shownId) {
    setShownId(selectedId);
    setMasters(null);
    setActionError(null);
    setPlannedShots([]);
    setActs(null);
    setChanges(null);
  }

  // The production on screen now. An answer can take minutes, and by then another one
  // may be open: its results must never land there.
  const openIdRef = useRef(selectedId);
  useEffect(() => {
    openIdRef.current = selectedId;
  }, [selectedId]);
  const isOpen = (productionId: string) => openIdRef.current === productionId;

  useEffect(() => {
    if (!selectedId) {
      return;
    }
    let cancelled = false;
    getStudioProduction(selectedId)
      .then((detail) => {
        if (!cancelled) {
          setPlannedShots(detail.scenes.flatMap((scene) => scene.shots));
        }
      })
      .catch(() => undefined);
    getStudioActs(selectedId)
      .then((payload) => {
        if (!cancelled) {
          setActs(payload.acts.length > 0 ? payload : null);
        }
      })
      .catch(() => undefined);
    getStudioChanges(selectedId)
      .then((payload) => {
        if (!cancelled) {
          setChanges(payload);
        }
      })
      .catch(() => undefined);
    getStudioMasters(selectedId)
      .then((payload) => {
        if (!cancelled) {
          setMasters(payload);
          setActiveMasterId(firstCut(payload.masters)?.asset_id ?? null);
        }
      })
      .catch((loadError: unknown) => {
        if (!cancelled) {
          setMasters(null);
          setActionError(loadError instanceof Error ? loadError.message : "Unable to load masters.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  // While the studio works on the changes, watch for the new cut.
  const working = changes?.status === "in_production" && changes.busy !== null;
  useEffect(() => {
    if (!selectedId || !working) {
      return;
    }
    let cancelled = false;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const latest = await getStudioChanges(selectedId);
          if (cancelled || latest.busy) {
            return;
          }
          const refreshed = await getStudioMasters(selectedId);
          if (cancelled) {
            return;
          }
          setChanges(latest);
          setMasters(refreshed);
          setActiveMasterId(firstCut(refreshed.masters)?.asset_id ?? null);
          await loadProductions();
        } catch {
          // A missed poll is retried on the next tick.
        }
      })();
    }, CHANGES_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [selectedId, working, loadProductions]);

  function changesError(cause: unknown) {
    setActionError(
      operatorRecoveryMessage(cause instanceof Error ? cause.message : "Unable to work out the changes."),
    );
  }

  /** Have the Director read the open notes. The notes are saved whatever happens here. */
  async function planChanges(productionId: string, note = "") {
    setPlanningId(productionId);
    setActionError(null);
    try {
      const planned = await planStudioChanges(productionId, note);
      if (isOpen(productionId)) {
        setChanges(planned);
        if (note) {
          setNotes("");
        }
      }
    } catch (planError) {
      const latest = await getStudioChanges(productionId).catch(() => null);
      if (isOpen(productionId)) {
        changesError(planError);
        setChanges(latest);
      }
    } finally {
      setPlanningId((current) => (current === productionId ? null : current));
    }
  }

  async function makeChanges(planId: string, items: string[], newCap: number | null) {
    if (!selectedId) {
      return;
    }
    const productionId = selectedId;
    setPending(true);
    setActionError(null);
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
      if (isOpen(productionId)) {
        changesError(applyError);
      }
    } finally {
      const latest = await getStudioChanges(productionId).catch(() => null);
      if (isOpen(productionId)) {
        setChanges(latest);
      }
      setPending(false);
    }
  }

  async function decide(decision: "approve" | "changes") {
    if (!selectedId) {
      return;
    }
    if (decision === "changes" && !notes.trim()) {
      setActionError("Write a note so the studio knows what to change.");
      return;
    }
    const productionId = selectedId;
    setPending(true);
    setActionError(null);
    try {
      if (activeAct) {
        await reviewStudioAct(productionId, activeAct.number, decision, notes.trim());
      } else {
        await reviewStudioProduction(productionId, decision, notes.trim(), activeMasterId ?? undefined);
      }
      if (isOpen(productionId)) {
        setNotes("");
      }
      const refreshed = await getStudioMasters(productionId);
      const refreshedActs = await getStudioActs(productionId).catch(() => null);
      if (isOpen(productionId)) {
        setMasters(refreshed);
        setActs(refreshedActs && refreshedActs.acts.length > 0 ? refreshedActs : null);
      }
      await loadProductions();
      if (decision === "changes") {
        void planChanges(productionId);
      }
    } catch (reviewError) {
      if (isOpen(productionId)) {
        setActionError(
          operatorRecoveryMessage(
            reviewError instanceof Error ? reviewError.message : "Unable to save the decision.",
          ),
        );
      }
    } finally {
      setPending(false);
    }
  }

  const activeMaster = masters?.masters.find((m) => m.asset_id === activeMasterId) ?? null;
  const timeline = timelineSegments(masterShots(activeMaster, plannedShots));
  const inReview = masters?.status === "in_review";
  // Notes on an earlier render say nothing about this one.
  const finalReview =
    masters?.final_review && masters.final_review.master_asset_id === activeMasterId ? masters.final_review : null;
  const canAddNote = masters?.status === "in_production" && changes !== null && !working && !planning;
  const activeAct = activeMaster?.metadata.act ?? null;
  const actsWaiting = !activeAct && (acts?.waiting_on.length ?? 0) > 0;

  return (
    <div className="page shell-page">
      <PageHeader
        title="Screening room"
        description="Watch each rendered cut, then approve it for delivery or send it back with notes."
      />

      <Panel title="Productions">
        {loading && <p className="muted">Loading productions...</p>}
        {error && (
          <SystemMessage tone="critical" title="Productions are unavailable">
            {error}
            <OperatorAuthErrorAction error={error} />
          </SystemMessage>
        )}
        {!loading && !error && productions.length === 0 && (
          <EmptyState title="Nothing to screen yet" compact>
            Productions appear here once they are shooting, in review or delivered.
          </EmptyState>
        )}
        <ul className="card-list" aria-label="Productions">
          {productions.map((production) => (
            <li
              key={production.production_id}
              className={`info-card${production.production_id === selectedId ? " selected" : ""}`}
            >
              <div className="panel-title-row">
                <h3>
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => setSelectedId(production.production_id)}
                    aria-pressed={production.production_id === selectedId}
                  >
                    {production.title}
                  </button>
                </h3>
                <StatusBadge tone={productionStatusTone(production.status)}>
                  {productionStatusLabel(production.status)}
                </StatusBadge>
              </div>
              <p className="muted">Updated {formatDateTime(production.updated_at)}</p>
            </li>
          ))}
        </ul>
      </Panel>

      {masters && (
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
                <div className="screening-player">
                  <video
                    key={activeMaster.asset_id}
                    ref={playerRef}
                    controls
                    preload="metadata"
                    src={studioAssetUrl(masters.production_id, activeMaster.asset_id)}
                    style={{ maxWidth: "100%", maxHeight: "70vh", background: "#000" }}
                  />
                  <VideoActions
                    key={`actions-${activeMaster.asset_id}`}
                    productionId={masters.production_id}
                    assetId={activeMaster.asset_id}
                    name={`${productions.find((p) => p.production_id === masters.production_id)?.title ?? "Video"} - ${studioMasterLabel(activeMaster)}`}
                  />
                  {timeline.length > 0 && (
                    <div className="studio-timeline" role="group" aria-label="Shot timeline">
                      {timeline.map((segment) => (
                        <button
                          key={segment.shotId}
                          type="button"
                          className="secondary-button"
                          style={{ flexGrow: Math.max(segment.durationS, 0.5) }}
                          title={`${segment.shotId}: ${segment.label}`}
                          onClick={() => {
                            if (playerRef.current) {
                              playerRef.current.currentTime = segment.startS;
                            }
                          }}
                        >
                          {segment.shotId}
                        </button>
                      ))}
                    </div>
                  )}
                  {(activeMaster.metadata.chapters ?? []).length > 0 && (
                    <div className="studio-timeline" role="group" aria-label="Chapters">
                      {(activeMaster.metadata.chapters ?? []).map((chapter) => (
                        <button
                          key={`${chapter.start_s}-${chapter.title}`}
                          type="button"
                          className="secondary-button"
                          onClick={() => {
                            if (playerRef.current) {
                              playerRef.current.currentTime = chapter.start_s;
                            }
                          }}
                        >
                          {chapterTimestamp(chapter.start_s)} {chapter.title}
                        </button>
                      ))}
                    </div>
                  )}
                  {(masters.render?.chapter_issues ?? []).length > 0 && (
                    <SystemMessage tone="warning" title="YouTube chapters">
                      {(masters.render?.chapter_issues ?? []).join("; ")}
                    </SystemMessage>
                  )}
                  <dl className="card-meta">
                    <div>
                      <dt>Length</dt>
                      <dd>{activeMaster.duration_s?.toFixed(1) ?? "?"} s</dd>
                    </div>
                    <div>
                      <dt>Size</dt>
                      <dd>
                        {activeMaster.width}x{activeMaster.height}
                      </dd>
                    </div>
                    <div>
                      <dt>Loudness</dt>
                      <dd>{activeMaster.metadata.measurements?.integrated_lufs ?? "?"} LUFS</dd>
                    </div>
                  </dl>
                  {activeMaster.metadata.provenance?.disclosure ? (
                    <SystemMessage tone="info" title={`AI label: ${activeMaster.metadata.provenance.disclosure.label}`}>
                      {activeMaster.metadata.provenance.disclosure.how}{" "}
                      <a
                        href={studioProvenanceUrl(masters.production_id, activeMaster.asset_id)}
                        target="_blank"
                        rel="noreferrer"
                      >
                        View provenance
                      </a>
                    </SystemMessage>
                  ) : (
                    <SystemMessage tone="warning" title="No provenance">
                      Render this cut again so it carries its provenance and AI label before approval.
                    </SystemMessage>
                  )}
                  {(activeMaster.metadata.technical_issues ?? []).length > 0 ? (
                    <SystemMessage tone="warning" title="Technical check">
                      {(activeMaster.metadata.technical_issues ?? []).join("; ")}
                    </SystemMessage>
                  ) : (
                    <p className="muted">Technical check passed.</p>
                  )}
                  {(activeMaster.metadata.captions_too_fast ?? []).length > 0 && (
                    <SystemMessage tone="info" title="Some captions go by fast">
                      Most people can&apos;t read these in time. Ask for a longer shot or a shorter line:{" "}
                      {(activeMaster.metadata.captions_too_fast ?? []).map((line) => `“${line}”`).join(", ")}
                    </SystemMessage>
                  )}
                </div>
              )}
              {finalReview && (
                <section aria-label="Studio notes">
                  <h3>Studio notes</h3>
                  {finalReview.status !== "reviewed" && (
                    <p className="muted">
                      The crew did not review this cut{finalReview.reason ? `: ${finalReview.reason}` : ""}.
                    </p>
                  )}
                  {finalReview.director && (
                    <SystemMessage
                      tone={finalReview.director.verdict === "ready" ? "info" : "warning"}
                      title={
                        finalReview.director.verdict === "ready"
                          ? "Director: ready for you"
                          : "Director: suggests changes"
                      }
                    >
                      {finalReview.director.summary}
                      <ul>
                        {finalReview.director.notes.map((note) => (
                          <li key={note}>{note}</li>
                        ))}
                      </ul>
                    </SystemMessage>
                  )}
                  {finalReview.mix && (
                    <>
                      <p>
                        Mix Reviewer:{" "}
                        {Object.entries(finalReview.mix.scores)
                          .map(([key, score]) => `${key.replace(/_/g, " ")} ${score}/10`)
                          .join(", ")}
                        {!finalReview.mix.heard && " (picture only, the sound was not reviewed)"}
                      </p>
                      <ul>
                        {finalReview.mix.notes.map((note) => (
                          <li key={note}>{note}</li>
                        ))}
                      </ul>
                    </>
                  )}
                </section>
              )}
              {masters.thumbnail && (
                <figure className="screening-thumbnail">
                  {/* The asset route is behind operator auth and already serves a sized
                      thumbnail, so next/image optimization adds nothing here. */}
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={studioAssetUrl(masters.production_id, masters.thumbnail.asset_id)}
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

          {acts && (
            <ul className="card-list" aria-label="Act screenings">
              {acts.acts.map((act) => (
                <li key={act.act} className="info-card">
                  <div className="panel-title-row">
                    <h3>
                      Act {act.act}
                      {act.title ? `: ${act.title}` : ""}
                    </h3>
                    <StatusBadge
                      tone={act.decision === "approved" ? "healthy" : act.decision === "changes" ? "warning" : "info"}
                    >
                      {act.decision === "approved" ? "Approved" : act.decision === "changes" ? "Sent back" : "To screen"}
                    </StatusBadge>
                  </div>
                  {act.notes && <p>{act.notes}</p>}
                </li>
              ))}
            </ul>
          )}
          {actsWaiting && (
            <p className="muted">
              Screen each act from its tab first. The film can be approved once acts{" "}
              {acts?.waiting_on.join(", ")} are approved.
            </p>
          )}

          {changes && changes.status === "in_production" && (
            <ChangePlan
              key={changes.plan?.id ?? "none"}
              productionId={masters.production_id}
              changes={changes}
              planning={planning}
              disabled={pending}
              onPlan={() => void planChanges(masters.production_id)}
              onAgree={(planId, items, newCap) => void makeChanges(planId, items, newCap)}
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
          {actionError && (
            <SystemMessage tone="critical" title="That did not work">
              {actionError}
              <OperatorAuthErrorAction error={actionError} />
            </SystemMessage>
          )}
          {canAddNote ? (
            <div className="inline-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={pending || !notes.trim()}
                onClick={() => void planChanges(masters.production_id, notes.trim())}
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

          {masters.reviews.length > 0 && (
            <ul className="card-list" aria-label="Review history">
              {[...masters.reviews].reverse().map((review) => (
                <li key={review.at} className="info-card">
                  <div className="panel-title-row">
                    <h3>{review.decision === "approve" ? "Approved" : "Sent back"}</h3>
                    <span className="muted">{formatDateTime(review.at)}</span>
                  </div>
                  {review.notes && <p>{review.notes}</p>}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}
    </div>
  );
}
