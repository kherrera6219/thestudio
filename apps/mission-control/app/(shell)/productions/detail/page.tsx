"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { OperatorAuthErrorAction } from "../../../components/operator-auth-error-action";
import { PageHeader } from "../../../components/page-header";
import { Panel } from "../../../components/panel";
import { EmptyState, StatusBadge, SystemMessage } from "../../../components/status";
import {
  approveStudioEstimate,
  getStudioProduction,
  getStudioRunState,
  getStudioStatusSheet,
  listStudioAssets,
  lockStudioBrief,
  reviewStudioRights,
  startStudioProduction,
  writeStudioScript,
  type StudioAsset,
  type StudioCreativePlan,
  type StudioProductionDetail,
  type StudioRunState,
  type StudioStatusSheet,
} from "../../../lib/api-client";
import { operatorRecoveryMessage } from "../../../lib/operator-auth-error";
import { artDecisions, productionStatusLabel, productionStatusTone } from "../../../lib/studio";
import { useLoadData } from "../../../lib/use-load-data";
import { AssetLibrary } from "./asset-library";
import { BriefList, BriefPanel } from "./brief-panel";
import { CreativePlan } from "./creative-plan";
import { ProducerChat } from "./producer-chat";
import { ProducerUpdate } from "./producer-update";
import { ShotBoard } from "./shot-board";
import { CostPanel, RunPanel, StatusSheetPanel } from "./side-panels";
import { StageBar } from "./stage-bar";

const RUN_POLL_MS = 5_000;

function errorText(error: unknown, fallback: string): string {
  return operatorRecoveryMessage(error instanceof Error ? error.message : fallback);
}

function ProductionDetail({ productionId }: { productionId: string }) {
  const [production, setProduction] = useState<StudioProductionDetail | null>(null);
  const [assets, setAssets] = useState<StudioAsset[]>([]);
  const [sheet, setSheet] = useState<StudioStatusSheet | null>(null);
  const [run, setRun] = useState<StudioRunState | null>(null);
  const [cap, setCap] = useState("");
  const [scriptStatus, setScriptStatus] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const [detail, files, status] = await Promise.all([
        getStudioProduction(productionId),
        listStudioAssets(productionId).catch(() => []),
        getStudioStatusSheet(productionId).catch(() => null),
      ]);
      setProduction(detail);
      setAssets(files);
      setSheet(status);
      setLoadError(null);
      setCap((current) => current || (detail.cost_cap_usd ? String(detail.cost_cap_usd) : ""));
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Unable to load the production.");
    }
  }, [productionId]);

  useLoadData(reload, { key: productionId });

  const status = production?.status ?? "";
  const watching = status === "in_production" || run?.running === true;

  useEffect(() => {
    if (!watching) {
      return;
    }
    let cancelled = false;
    const tick = async () => {
      try {
        const [state, latest] = await Promise.all([
          getStudioRunState(productionId),
          getStudioStatusSheet(productionId).catch(() => null),
        ]);
        if (cancelled) {
          return;
        }
        setRun(state);
        setSheet((current) => latest ?? current);
        if (!state.running) {
          await reload();
        }
      } catch {
        // A missed poll is retried on the next tick.
      }
    };
    void tick();
    const timer = window.setInterval(() => void tick(), RUN_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [productionId, watching, reload]);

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
  const running = run?.running === true || busy === "produce";
  const creative = production.metadata.direction as StudioCreativePlan | undefined;
  const waitingArt = status === "in_production" && !running ? artDecisions(production.metadata.pipeline) : [];

  const produce = (redoReferences: string[] = []) =>
    act("produce", async () => {
      await startStudioProduction(productionId, redoReferences);
      setRun((current) => (current ? { ...current, running: true } : current));
    });

  return (
    <>
      <PageHeader
        title={production.title}
        actions={<StatusBadge tone={productionStatusTone(status)}>{productionStatusLabel(status)}</StatusBadge>}
      />
      <StageBar status={status} />

      {actionError && (
        <SystemMessage tone="critical" title="That step did not finish">
          {actionError}
          <OperatorAuthErrorAction error={actionError} />
        </SystemMessage>
      )}

      {inDraft ? (
        <div className="production-workspace draft">
          <ProducerChat
            productionId={productionId}
            conversation={production.metadata.producer ?? {}}
            disabled={busy !== null}
            onTurn={reload}
          />
          <BriefPanel
            production={production}
            busy={busy}
            cap={cap}
            onCapChange={setCap}
            onRights={() => void act("rights", () => reviewStudioRights(productionId))}
            onLock={(capUsd, note) => void act("lock", () => lockStudioBrief(productionId, capUsd, note))}
          />
        </div>
      ) : (
        <div className="production-workspace">
          <div className="production-main">
            <ProducerUpdate
              production={production}
              busy={busy}
              running={running}
              stopped={run !== null && !running}
              scriptStatus={scriptStatus}
              waitingArt={waitingArt}
              cap={cap}
              onCapChange={setCap}
              onScript={() =>
                void act("script", async () => {
                  const result = await writeStudioScript(productionId);
                  setScriptStatus(String(result.status ?? ""));
                })
              }
              onApprove={(capUsd) => void act("approve", () => approveStudioEstimate(productionId, capUsd))}
              onProduce={(redo) => void produce(redo)}
            />
            <ShotBoard scenes={production.scenes} />
            {creative && (creative.plan || creative.style_guide || creative.set_aside) && (
              <CreativePlan creative={creative} />
            )}
            <AssetLibrary productionId={productionId} assets={assets} />
          </div>
          <div className="production-side">
            <CostPanel production={production} />
            {run && <RunPanel run={run} />}
            {sheet && <StatusSheetPanel sheet={sheet} />}
            <Panel title="Brief">
              <BriefList brief={production.brief} />
            </Panel>
          </div>
        </div>
      )}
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
