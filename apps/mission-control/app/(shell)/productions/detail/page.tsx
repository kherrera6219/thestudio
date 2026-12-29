"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { OperatorAuthErrorAction } from "../../../components/operator-auth-error-action";
import { PageHeader } from "../../../components/page-header";
import { Panel } from "../../../components/panel";
import { StatusBadge, SystemMessage } from "../../../components/status";
import { StepProblem } from "../../../components/step-problem";
import {
  approveStudioEstimate,
  errorWords,
  lockStudioBrief,
  makeStudioDraft,
  reviewStudioRights,
  startStudioProduction,
  type StudioCreativePlan,
  type StudioProductionDetail,
  type StudioStepProblem,
  writeStudioScript,
} from "../../../lib/api-client";
import { operatorRecoveryMessage } from "../../../lib/operator-auth-error";
import { productionStatusLabel, productionStatusTone, uncheckedPictures } from "../../../lib/studio";
import { AssetLibrary } from "./asset-library";
import { BriefList, BriefPanel } from "./brief-panel";
import { CreativePlan } from "./creative-plan";
import { Cuts } from "./cuts";
import { DraftFilm } from "./draft-film";
import { LookAndCast } from "./look-and-cast";
import { NextStep } from "./next-step";
import { ProducerChat } from "./producer-chat";
import { ProducerUpdate } from "./producer-update";
import { ShotBoard } from "./shot-board";
import { CostPanel, CreativeRecordPanel, KeepOrDeletePanel, RunPanel, StatusSheetPanel } from "./side-panels";
import { situationOf } from "./situation";
import { StageBar } from "./stage-bar";
import { Storyboard } from "./storyboard";
import { stepOf, useProduction, type ProductionState } from "./use-production";

type Act = (label: string, work: () => Promise<unknown>) => void;

function ProductionDetail({ productionId }: { productionId: string }) {
  const state = useProduction(productionId);
  const { production, loadError, reload } = state;
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function act(label: string, work: () => Promise<unknown>) {
    setBusy(label);
    setActionError(null);
    try {
      await work();
      await reload();
    } catch (error) {
      setActionError(operatorRecoveryMessage(errorWords(error, "That step failed.")));
    } finally {
      setBusy(null);
    }
  }

  if (!production) {
    return (
      <>
        <PageHeader title="Production" />
        {loadError ? (
          <SystemMessage tone="critical" title="The production is unavailable">
            {loadError}
            <OperatorAuthErrorAction error={loadError} />
          </SystemMessage>
        ) : (
          <p className="muted">Loading the production...</p>
        )}
      </>
    );
  }

  const { status } = production;
  const problem = busy || production.running_job ? null : (production.step_problem ?? null);
  const parts = {
    state,
    production,
    act: (label: string, work: () => Promise<unknown>) => void act(label, work),
    busy: busy ?? stepOf(production),
  };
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

      {status === "draft" ? (
        <Briefing {...parts} problem={problem?.kind === "producer" ? problem : null} />
      ) : (
        <Making {...parts} starting={busy === "produce"} />
      )}
    </>
  );
}

type PartProps = {
  state: ProductionState;
  production: StudioProductionDetail;
  act: Act;
  /** What runs now, started here or anywhere else. */
  busy: string | null;
};

/** The conversation with the Producer beside the brief it fills. */
function Briefing({ state, production, act, busy, problem }: PartProps & { problem: StudioStepProblem | null }) {
  const { production_id: productionId } = production;
  const job = production.running_job ?? null;
  const onRights = () => act("rights", () => reviewStudioRights(productionId));
  const onLock = (capUsd: number, note: string) => act("lock", () => lockStudioBrief(productionId, capUsd, note));
  return (
    <>
      <div className="production-workspace draft">
        <ProducerChat
          productionId={productionId}
          conversation={production.metadata.producer ?? {}}
          job={job?.kind === "producer" ? job : null}
          problem={problem}
          disabled={busy !== null}
          onTurn={state.reload}
          nextStep={
            <NextStep production={production} busy={busy} cap={state.cap} onRights={onRights} onLock={onLock} />
          }
        />
        <BriefPanel
          production={production}
          busy={busy}
          cap={state.cap}
          onCapChange={state.setCap}
          onRights={onRights}
          onLock={onLock}
          onStop={state.reload}
        />
      </div>
      <LookAndCast production={production} assets={state.files.assets} busy={busy} act={act} />
      <KeepOrDeletePanel production={production} />
    </>
  );
}

/** Everything after the brief is locked: what the Producer says, the shots and what they cost. */
function Making({ state, production, act, busy, starting }: PartProps & { starting: boolean }) {
  const { production_id: productionId } = production;
  const { run, files, sheet } = state;
  const creative = production.metadata.direction as StudioCreativePlan | undefined;
  return (
    <div className="production-workspace">
      <div className="production-main">
        <ProducerUpdate
          production={production}
          busy={busy}
          situation={situationOf(production, run, starting)}
          unchecked={uncheckedPictures(files.assets)}
          cap={state.cap}
          onCapChange={state.setCap}
          onScript={(notes) => act("script", () => writeStudioScript(productionId, notes))}
          onApprove={(capUsd) => act("approve", () => approveStudioEstimate(productionId, capUsd))}
          onProduce={(redoReferences = [], filmWithout = [], usePictures = []) =>
            act("produce", async () => {
              await startStudioProduction(productionId, redoReferences, filmWithout, usePictures);
              state.markRunning();
            })
          }
          onStop={state.reload}
        />
        <Storyboard production={production} busy={busy} act={act} />
        <LookAndCast production={production} assets={files.assets} busy={busy} act={act} />
        <DraftFilm
          production={production}
          takes={state.takes}
          busy={busy}
          onMake={() => act("draft", () => makeStudioDraft(productionId))}
        />
        <Cuts production={production} takes={state.takes} />
        <ShotBoard
          productionId={productionId}
          title={production.title}
          scenes={production.scenes}
          takes={state.takes}
        />
        {creative && (creative.plan || creative.style_guide || creative.set_aside) && (
          <CreativePlan creative={creative} />
        )}
        <AssetLibrary
          productionId={productionId}
          assets={files.assets}
          total={files.total}
          onMore={state.showMoreFiles}
        />
      </div>
      <div className="production-side">
        <CostPanel production={production} />
        {run && <RunPanel run={run} job={production.running_job} />}
        {sheet && <StatusSheetPanel sheet={sheet} />}
        <Panel title="Brief">
          <BriefList brief={production.brief} />
        </Panel>
        <CreativeRecordPanel production={production} />
        <KeepOrDeletePanel production={production} />
      </div>
    </div>
  );
}

function SelectedProduction() {
  const productionId = useSearchParams().get("id") ?? "";
  if (!productionId) {
    return (
      <>
        <PageHeader title="No production selected" />
        <p className="muted">
          Pick one from <Link href="/productions">Productions</Link>.
        </p>
      </>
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
