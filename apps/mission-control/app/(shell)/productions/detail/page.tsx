"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";

import { OperatorAuthErrorAction } from "../../../components/operator-auth-error-action";
import { PageHeader } from "../../../components/page-header";
import { Panel } from "../../../components/panel";
import { EmptyState, StatusBadge, SystemMessage } from "../../../components/status";
import { StepProblem } from "../../../components/step-problem";
import {
  approveStudioEstimate,
  errorWords,
  getStudioProduction,
  getStudioRunState,
  getStudioStatusSheet,
  listStudioAssets,
  listStudioTakes,
  lockStudioBrief,
  reviewStudioRights,
  startStudioProduction,
  type StudioAsset,
  type StudioAssetList,
  type StudioCreativePlan,
  type StudioProductionDetail,
  type StudioRunState,
  type StudioStatusSheet,
  writeStudioScript,
} from "../../../lib/api-client";
import { operatorRecoveryMessage } from "../../../lib/operator-auth-error";
import { artDecisions, missingReferences, productionStatusLabel, productionStatusTone } from "../../../lib/studio";
import { useLoadData } from "../../../lib/use-load-data";
import { IDLE_POLL_MS, STEP_POLL_MS, useWatch } from "../../../lib/use-watch";
import { AssetLibrary } from "./asset-library";
import { BriefList, BriefPanel } from "./brief-panel";
import { CreativePlan } from "./creative-plan";
import { ProducerChat } from "./producer-chat";
import { ProducerUpdate } from "./producer-update";
import { ShotBoard } from "./shot-board";
import { CostPanel, CreativeRecordPanel, KeepOrDeletePanel, RunPanel, StatusSheetPanel } from "./side-panels";
import { StageBar } from "./stage-bar";

const RUN_POLL_MS = 5_000;
const FILES_STEP = 200;
// Somebody is waiting for it to stop.
const STOP_POLL_MS = 1_500;
// One slow step before or between the runs. Its page follows it; nothing is filmed yet.
const STEPS = new Set(["producer", "rights", "script", "storyboard", "notes"]);

function errorText(error: unknown, fallback: string): string {
  return operatorRecoveryMessage(errorWords(error, fallback));
}

function ProductionDetail({ productionId }: { productionId: string }) {
  const [production, setProduction] = useState<StudioProductionDetail | null>(null);
  const [files, setFiles] = useState<StudioAssetList>({ assets: [], total: 0 });
  // How many files the list shows; a long film has thousands.
  const [filesShown, setFilesShown] = useState(FILES_STEP);
  const [takes, setTakes] = useState<StudioAsset[]>([]);
  const [sheet, setSheet] = useState<StudioStatusSheet | null>(null);
  const [run, setRun] = useState<StudioRunState | null>(null);
  // Null until there is a cap or the person types one, so that a reload never refills a field
  // they just emptied.
  const [cap, setCap] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  // Answers can overtake each other; an older one must not bring back what is over.
  const asked = useRef(0);
  const shown = useRef(0);
  const look = useCallback(async () => {
    const turn = ++asked.current;
    const detail = await getStudioProduction(productionId);
    if (turn > shown.current) {
      shown.current = turn;
      setProduction(detail);
    }
    return detail;
  }, [productionId]);

  const reload = useCallback(async () => {
    try {
      const [detail, made, clips, status] = await Promise.all([
        look(),
        listStudioAssets(productionId, filesShown).catch(() => null),
        listStudioTakes(productionId).catch(() => null),
        getStudioStatusSheet(productionId).catch(() => null),
      ]);
      // A list that failed to load keeps what is on screen, and so a shot that is playing.
      setFiles((current) => made ?? current);
      setTakes((current) => clips ?? current);
      setSheet((current) => status ?? current);
      setLoadError(null);
      setCap((current) => current ?? (detail.cost_cap_usd ? String(detail.cost_cap_usd) : null));
    } catch (error) {
      setLoadError(errorWords(error, "Unable to load the production."));
    }
  }, [productionId, filesShown, look]);

  useLoadData(reload, { key: `${productionId} ${filesShown}` });

  const status = production?.status ?? "";
  const job = production?.running_job ?? null;
  const step = job && STEPS.has(job.kind) ? job.kind : null;
  const watching = status === "in_production" || run?.running === true || (job !== null && !step);
  const stopping = Boolean(job?.stop_requested_at);

  useEffect(() => {
    if (!watching) {
      return;
    }
    let cancelled = false;
    const tick = async () => {
      try {
        const state = await getStudioRunState(productionId);
        if (cancelled) {
          return;
        }
        setRun(state);
        // While it runs too, so each shot can be watched as soon as it is filmed.
        await reload();
      } catch {
        // A missed poll is retried on the next tick.
      }
    };
    void tick();
    const timer = window.setInterval(() => void tick(), stopping ? STOP_POLL_MS : RUN_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [productionId, watching, stopping, reload]);

  // A slow step may have been started here, before a reload, or in another window.
  useWatch(
    async () => {
      try {
        const detail = await look();
        const over = step !== null && !detail.running_job;
        if (over || detail.updated_at !== production?.updated_at || detail.status !== status) {
          await reload();
        }
      } catch {
        // A missed look is made up for by the next one.
      }
    },
    step ? STEP_POLL_MS : IDLE_POLL_MS,
  );

  async function act(label: string, work: () => Promise<unknown>) {
    setBusy(label);
    setActionError(null);
    try {
      await work();
      await reload();
    } catch (error) {
      setActionError(errorText(error, "That step failed."));
    } finally {
      setBusy(null);
    }
  }

  if (loadError && !production) {
    return (
      <SystemMessage tone="critical" title="The production is unavailable">
        {loadError}
        <OperatorAuthErrorAction error={loadError} />
      </SystemMessage>
    );
  }

  if (!production) {
    return <p className="muted">Loading the production...</p>;
  }

  const inDraft = status === "draft";
  const occupied = busy ?? step;
  const problem = busy || job ? null : (production.step_problem ?? null);
  const running = run?.running === true || busy === "produce";
  const creative = production.metadata.direction as StudioCreativePlan | undefined;
  const notesWaiting = status === "in_production" && run?.notes_waiting === true;
  const waiting = status === "in_production" && !running && !notesWaiting;
  // The studio went away in the middle of the last run, so what earlier runs reported is old.
  const interrupted = waiting ? (production.interrupted_run ?? null) : null;
  const stoppedRun = waiting ? (production.stopped_run ?? null) : null;
  const deciding = waiting && !interrupted && !stoppedRun;
  const waitingArt = deciding ? artDecisions(production.metadata.pipeline) : [];
  const missing = deciding ? missingReferences(production.metadata.pipeline) : [];

  const produce = (redoReferences: string[] = [], filmWithout: string[] = []) =>
    act("produce", async () => {
      await startStudioProduction(productionId, redoReferences, filmWithout);
      setRun((current) => (current ? { ...current, running: true } : current));
    });

  return (
    <>
      <PageHeader
        title={production.title}
        actions={<StatusBadge tone={productionStatusTone(status)}>{productionStatusLabel(status)}</StatusBadge>}
      />
      <StageBar status={status} />

      {production.metadata.sample === true && (
        <SystemMessage tone="warning" title="Sample film">
          Made of free test patterns to try the studio. It can&apos;t be approved or delivered.
        </SystemMessage>
      )}

      {actionError && (
        <SystemMessage tone="critical" title="That step did not finish">
          {actionError}
          <OperatorAuthErrorAction error={actionError} />
        </SystemMessage>
      )}

      {problem && !actionError && problem.kind !== "producer" && <StepProblem problem={problem} />}

      {inDraft ? (
        <div className="production-workspace draft">
          <ProducerChat
            productionId={productionId}
            conversation={production.metadata.producer ?? {}}
            job={step === "producer" ? job : null}
            problem={problem?.kind === "producer" ? problem : null}
            disabled={occupied !== null}
            onTurn={reload}
          />
          <BriefPanel
            production={production}
            busy={occupied}
            cap={cap ?? ""}
            onCapChange={setCap}
            onRights={() => void act("rights", () => reviewStudioRights(productionId))}
            onLock={(capUsd, note) => void act("lock", () => lockStudioBrief(productionId, capUsd, note))}
            onStop={reload}
          />
        </div>
      ) : (
        <div className="production-workspace">
          <div className="production-main">
            <ProducerUpdate
              production={production}
              busy={occupied}
              running={running}
              stopped={run !== null && !running}
              notesWaiting={notesWaiting}
              interrupted={interrupted}
              stoppedRun={stoppedRun}
              waitingArt={waitingArt}
              missing={missing}
              cap={cap ?? ""}
              onCapChange={setCap}
              onScript={() => void act("script", () => writeStudioScript(productionId))}
              onApprove={(capUsd) => void act("approve", () => approveStudioEstimate(productionId, capUsd))}
              onProduce={(redo, without) => void produce(redo, without)}
              onStop={reload}
            />
            <ShotBoard
              productionId={productionId}
              title={production.title}
              scenes={production.scenes}
              takes={takes}
            />
            {creative && (creative.plan || creative.style_guide || creative.set_aside) && (
              <CreativePlan creative={creative} />
            )}
            <AssetLibrary
              productionId={productionId}
              assets={files.assets}
              total={files.total}
              onMore={() => setFilesShown((shown) => shown + FILES_STEP)}
            />
          </div>
          <div className="production-side">
            <CostPanel production={production} />
            {run && <RunPanel run={run} />}
            {sheet && <StatusSheetPanel sheet={sheet} />}
            <Panel title="Brief">
              <BriefList brief={production.brief} />
            </Panel>
            <CreativeRecordPanel production={production} />
            <KeepOrDeletePanel production={production} />
          </div>
        </div>
      )}
      {inDraft && <KeepOrDeletePanel production={production} />}
    </>
  );
}

function SelectedProduction() {
  const productionId = useSearchParams().get("id") ?? "";
  if (!productionId) {
    return (
      <EmptyState title="No production selected">
        Pick one from <Link href="/productions">Productions</Link>.
      </EmptyState>
    );
  }
  return <ProductionDetail key={productionId} productionId={productionId} />;
}

export default function ProductionDetailPage() {
  return (
    <div className="page shell-page">
      <Suspense fallback={<p className="muted">Loading the production...</p>}>
        <SelectedProduction />
      </Suspense>
    </div>
  );
}
