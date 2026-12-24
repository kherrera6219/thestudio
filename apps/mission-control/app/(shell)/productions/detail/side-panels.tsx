import { Panel } from "../../../components/panel";
import type { StudioProductionDetail, StudioRunState, StudioStatusSheet } from "../../../lib/api-client";
import { plainName } from "../../../lib/producer";
import { capUsedPercent, usd } from "../../../lib/studio";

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

export function RunPanel({ run }: { run: StudioRunState }) {
  const steps: Array<[string, string | undefined]> = [
    ["Filming", run.pipeline.status],
    ["Quality check", run.qc.status],
    ["Edit and render", run.render.status],
  ];
  return (
    <Panel title="Progress">
      <dl className="brief-list" aria-live="polite">
        {steps.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value ? plainName(value) : "Not started"}</dd>
          </div>
        ))}
      </dl>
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
