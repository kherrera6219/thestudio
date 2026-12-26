import { TechnicalName } from "../../components/technical-name";
import { formatDateTime } from "../../lib/format";
import { laneName, madeWith, serviceName } from "../../lib/names";
import type { OperationsAgentRecord } from "../../lib/types";

/** Who a role is: what its AI model reads, or how a fixed step stands in for it. */
export function Persona({ agent }: { agent: OperationsAgentRecord }) {
  const persona = agent.persona_profile;
  const routing = {
    provider: String(persona.api_configuration.model_routing.provider),
    model: String(persona.api_configuration.model_routing.model),
  };
  return (
    <>
      <h3 className="section-title">Persona</h3>
      <p className="muted">{personaNote(agent)}</p>
      <dl>
        <div>
          <dt>Job title</dt>
          <dd>{persona.job_role.title}</dd>
        </div>
        <div>
          <dt>Scope</dt>
          <dd>{persona.job_role.scope}</dd>
        </div>
        <div>
          <dt>What they send</dt>
          <dd>
            {laneName(persona.protocol.primary_code)}
            <TechnicalName code={persona.protocol.primary_code} />
          </dd>
        </div>
        <div>
          <dt>Model</dt>
          <dd>
            {madeWith(routing.provider, routing.model)}
            <TechnicalName code={`${routing.provider}/${routing.model}`} />
          </dd>
        </div>
      </dl>
      <PersonaList title="Background" items={persona.education_certifications} />
      <PersonaList title="Traits" items={persona.traits_skills} />
      <PersonaList title="How they work" items={persona.methods_procedures} />
      <PersonaList title="What good work looks like" items={persona.quality_standards} />
      <PersonaList title="What they avoid" items={persona.avoid} />
      <PersonaList title="Works with" items={(persona.tools ?? []).flatMap(toolName)} />
      {(persona.project_guidance ?? []).length > 0 && (
        <>
          <h4 className="section-title">By kind of production</h4>
          <ul className="persona-list">
            {(persona.project_guidance ?? []).map((item) => (
              <li key={`${item.kind}-${item.key}`}>
                <strong>{item.key.replaceAll("_", " ")}:</strong> {item.text}
              </li>
            ))}
          </ul>
        </>
      )}
      <h4 className="section-title">Main instruction</h4>
      <p className="muted">{persona.master_instruction}</p>
      <h4 className="section-title">Standards they follow</h4>
      <ul className="summary-list">
        {persona.standards_alignment.map((item) => (
          <li key={item.standard_id}>
            <strong>
              {item.framework} ({item.version})
            </strong>
            <span>{item.role_mapping}</span>
          </li>
        ))}
      </ul>
      <h4 className="section-title">Sources</h4>
      <ul className="summary-list">
        {persona.evidence_sources.map((source) => (
          <li key={source.source_id}>
            <strong>{source.organization}</strong>
            <span>
              <a href={source.url} target="_blank" rel="noreferrer noopener">
                {source.title}
              </a>{" "}
              ({source.version}) - verified {formatDateTime(source.last_verified)}
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}

const STORES: Record<string, string> = { postgresql: "postgres", object_storage: "object-store" };

/** "redis (implemented)" is the live-update store. The model is shown above, so its line is left out. */
function toolName(tool: string): string[] {
  if (tool.startsWith("Primary model route:")) return [];
  const [, store] = /^(\w+) \(implemented\)$/.exec(tool) ?? [];
  return [store ? serviceName(STORES[store] ?? store) : tool];
}

function PersonaList({ title, items = [] }: { title: string; items?: string[] }) {
  if (items.length === 0) return null;
  return (
    <>
      <h4 className="section-title">{title}</h4>
      <ul className="persona-list">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </>
  );
}

/** Whether an AI model reads this persona today, or it only describes a fixed step. */
function personaNote(agent: OperationsAgentRecord): string {
  switch (agent.runs_as) {
    case "model":
      return "These are the instructions its AI model gets on every call.";
    case "shared":
      return `The ${agent.done_by ?? "lead role"} does this work, and its AI model gets this role's methods too.`;
    case "step":
      return "This role runs as a fixed studio step, so no AI model reads this persona today.";
    default:
      return "";
  }
}

/** How the role's job gets done, in plain words. */
export function runsAsText(agent: OperationsAgentRecord): string {
  switch (agent.runs_as) {
    case "model":
      return "Its own AI model";
    case "shared":
      return `Done by the ${agent.done_by ?? "lead role"}`;
    case "step":
      return "Studio step";
    default:
      return "Unknown";
  }
}
