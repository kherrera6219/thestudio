import { Panel } from "../../../components/panel";
import { SystemMessage } from "../../../components/status";
import type { StudioCreativePlan } from "../../../lib/api-client";

export function CreativePlan({ creative }: { creative: StudioCreativePlan }) {
  return (
    <Panel title="Creative plan" description="Made before the script. The writers, designers and camera follow it.">
      {creative.set_aside && (
        <SystemMessage tone="warning" title="The plan was set aside">
          {creative.set_aside}
        </SystemMessage>
      )}
      {creative.plan && (
        <>
          <h3>Director</h3>
          <p>{creative.plan.vision}</p>
          {creative.plan.beats.length > 0 && (
            <ol aria-label="Story beats">
              {creative.plan.beats.map((beat, index) => (
                <li key={index}>
                  <strong>{beat.title}</strong> {beat.purpose}
                </li>
              ))}
            </ol>
          )}
          {creative.plan.pacing && <p className="muted">{creative.plan.pacing}</p>}
        </>
      )}
      {creative.style_guide && (
        <>
          <h3>Production Designer</h3>
          <dl className="brief-list">
            {(["palette", "lighting", "camera", "texture"] as const).map((key) => (
              <div key={key}>
                <dt>{key[0].toUpperCase() + key.slice(1)}</dt>
                <dd>{creative.style_guide?.[key] || "Not set"}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
      {creative.audience?.hook && (
        <>
          <h3>Audience Analyst</h3>
          <p>{creative.audience.hook}</p>
        </>
      )}
      {creative.research && creative.research.facts.length > 0 && (
        <>
          <h3>Researcher</h3>
          {!creative.research.searched && (
            <p className="muted">No web search backed these facts, so check them yourself.</p>
          )}
          <ul aria-label="Researched facts">
            {creative.research.facts.map((item, index) => (
              <li key={index}>
                {item.fact}
                {item.source && <span className="muted"> ({item.source})</span>}
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}
