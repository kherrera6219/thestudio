import { useRouter } from "next/navigation";
import { useState } from "react";

import { useConfirm } from "../../../components/dialog-provider";
import { Panel } from "../../../components/panel";
import { SystemMessage } from "../../../components/status";
import {
  errorWords,
  getStudioCreativeRecord,
  studioExportUrl,
  type StudioProductionDetail,
  type StudioRunningJob,
  type StudioRunState,
  type StudioStatusSheet,
  trashStudioProduction,
} from "../../../lib/api-client";
import { electronSaveExport } from "../../../lib/electron-bridge";
import { downloadText } from "../../../lib/export";
import { plainName } from "../../../lib/producer";
import { withReference } from "../../../lib/reference";
import { capUsedPercent, usd } from "../../../lib/studio";
import { useIsElectron } from "../../../lib/use-is-electron";
import { safeFileName } from "../../../lib/video-files";

export function CostPanel({ production }: { production: StudioProductionDetail }) {
  const used = capUsedPercent(production.cost_actual_usd, production.cost_cap_usd);
  return (
    <Panel title="Cost">
      <p className="cost-spent">
        <strong>{usd(production.cost_actual_usd ?? 0)}</strong> spent of a {usd(production.cost_cap_usd)} cap
      </p>
      {used !== null && (
        <progress className="studio-cost-meter" max={100} value={used} aria-label="Share of the cap spent" />
      )}
      <p className="muted">Estimate: {usd(production.cost_estimate_usd)}</p>
      {used !== null && used >= 90 && <p>Close to the cap. The studio stops before it goes over.</p>}
    </Panel>
  );
}

/** How a step stands. While a run goes on, what an earlier run said about it is old. */
function stepWords(status: string | undefined, at: string | undefined, since: string | null): string {
  if (since && (!at || at < since)) return "Not done yet";
  return status ? plainName(status) : "Not started";
}

export function RunPanel({ run, job }: { run: StudioRunState; job: StudioRunningJob | null }) {
  const { pipeline, qc, render } = run;
  const steps = [
    // The status of the pipeline is the one of the whole run.
    { label: "Filming", report: pipeline, status: pipeline.shoot?.status ?? pipeline.status, at: pipeline.finished_at },
    { label: "Quality check", report: qc, status: qc.status, at: qc.reviewed_at },
    { label: "Edit and render", report: render, status: render.status, at: render.rendered_at },
  ];
  const since = run.running ? (job?.started_at ?? null) : null;
  // One failure is often in the report of its own step and in the one of the whole run.
  const failure = run.running ? undefined : steps.find(({ report }) => report.status === "failed" && report.error)?.report;
  return (
    <Panel title="Progress">
      <dl className="brief-list" aria-live="polite">
        {since && job?.step && (
          <div>
            <dt>Now</dt>
            <dd>{plainName(job.step)}</dd>
          </div>
        )}
        {steps.map(({ label, status, at }) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{stepWords(status, at, since)}</dd>
          </div>
        ))}
      </dl>
      {failure && (
        <SystemMessage tone="critical" title="The last run did not finish">
          {withReference(failure.error ?? "", failure.request_id)}
        </SystemMessage>
      )}
    </Panel>
  );
}

function SheetList({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) {
    return null;
  }
  return (
    <>
      <h3>{title}</h3>
      <ul aria-label={title}>
        {items.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ul>
    </>
  );
}

export function StatusSheetPanel({ sheet }: { sheet: StudioStatusSheet }) {
  return (
    <Panel title="Status sheet" description="What each AI agent reads before it starts a job.">
      <p>
        <strong>Now:</strong> {sheet.stage}
      </p>
      <SheetList title="Open notes" items={sheet.open.map((item) => `${item.by}: ${item.note}`)} />
      <SheetList title="Decided" items={sheet.decided} />
      <SheetList title="Done so far" items={sheet.done} />
      <SheetList title="Next" items={sheet.next} />
    </Panel>
  );
}

export function CreativeRecordPanel({ production }: { production: StudioProductionDetail }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function save() {
    setBusy(true);
    setProblem("");
    try {
      const record = await getStudioCreativeRecord(production.production_id);
      downloadText(record.text, `Creative record ${record.title}`);
    } catch {
      setProblem("The record could not be loaded. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel
      title="Your creative choices"
      description="Your messages, approvals and notes with their dates, for your own files. It helps to show what you contributed."
    >
      <button type="button" className="secondary-button" disabled={busy} onClick={() => void save()}>
        {busy ? "Saving…" : "Save as text"}
      </button>
      {problem && <p role="alert">{problem}</p>}
    </Panel>
  );
}

/** Take the whole production out of the studio as a file, or throw it away. */
export function KeepOrDeletePanel({ production }: { production: StudioProductionDetail }) {
  const { production_id: productionId, title } = production;
  const inElectron = useIsElectron();
  const router = useRouter();
  const confirm = useConfirm();
  const [busy, setBusy] = useState<"export" | "trash" | null>(null);
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");

  async function saveExport() {
    setBusy("export");
    setProblem("");
    setNote("Exporting. A long film takes a few minutes.");
    try {
      const result = await electronSaveExport({ productionId, name: title });
      setNote(result?.path ? `Saved to ${result.path}` : "");
      setProblem(result?.error ?? "");
    } catch {
      setNote("");
      setProblem("That did not work. Try again.");
    } finally {
      setBusy(null);
    }
  }

  async function moveToTrash() {
    const sure = await confirm({
      title: "Move this production to the trash?",
      message: `"${title}" leaves every list. You can put it back from Productions, Trash until its days there are over.`,
      confirmText: "Move to trash",
    });
    if (!sure) return;
    setBusy("trash");
    setProblem("");
    setNote("");
    try {
      await trashStudioProduction(productionId);
      router.push("/productions");
    } catch (error) {
      setProblem(errorWords(error, "That did not work. Try again."));
      setBusy(null);
    }
  }

  return (
    <Panel
      title="Export or delete"
      description="The export is one zip file: the finished films, captions, script and shots, your creative record, costs, provenance and activity log, with a checksum for each."
    >
      <div className="inline-actions">
        {inElectron ? (
          <button
            type="button"
            className="secondary-button"
            disabled={busy !== null}
            onClick={() => void saveExport()}
          >
            {busy === "export" ? "Exporting…" : "Export production"}
          </button>
        ) : (
          <a className="secondary-button" href={studioExportUrl(productionId)} download={`${safeFileName(title)}.zip`}>
            Export production
          </a>
        )}
        <button
          type="button"
          className="secondary-button"
          disabled={busy !== null}
          onClick={() => void moveToTrash()}
        >
          {busy === "trash" ? "Moving…" : "Move to trash"}
        </button>
      </div>
      {note && (
        <p role="status" className="muted">
          {note}
        </p>
      )}
      {problem && (
        <p role="alert" className="video-actions-error">
          {problem}
        </p>
      )}
    </Panel>
  );
}
