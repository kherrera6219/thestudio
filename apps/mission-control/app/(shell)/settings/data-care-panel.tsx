import { Panel } from "../../components/panel";
import care from "../../lib/data-care.json";

/** What is stored where, what each AI provider gets, and how to remove it. */
export function DataCarePanel({ title }: { title: string }) {
  return (
    <Panel
      id="your-data"
      title={title}
      description="theStudio runs on this PC and has no service of its own that collects anything. The AI models run at the providers you choose, so what they need to do their work goes to them."
    >
      <h3>What is stored here, and how to remove it</h3>
      <ul className="card-list" aria-label="Stored on this PC">
        {care.here.map((item) => (
          <li key={item.what} className="info-card">
            <h4>{item.what}</h4>
            <dl className="card-meta">
              <div>
                <dt>Where</dt>
                <dd>{item.where}</dd>
              </div>
              <div>
                <dt>How to remove it</dt>
                <dd>{item.remove}</dd>
              </div>
            </dl>
          </li>
        ))}
      </ul>
      <h3>What goes to each AI provider</h3>
      <ul className="card-list" aria-label="Sent to AI providers">
        {care.providers.map((provider) => (
          <li key={provider.id} className="info-card">
            <h4>{provider.name}</h4>
            <dl className="card-meta">
              <div>
                <dt>Used for</dt>
                <dd>{provider.used_for}</dd>
              </div>
              <div>
                <dt>What it gets</dt>
                <dd>{provider.sent}</dd>
              </div>
              <div>
                <dt>How long it keeps that</dt>
                <dd>
                  {provider.keeps}
                  {provider.terms_url && (
                    <>
                      {". "}
                      <a href={provider.terms_url} target="_blank" rel="noreferrer">
                        {provider.name}&apos;s terms
                      </a>
                    </>
                  )}
                </dd>
              </div>
            </dl>
          </li>
        ))}
      </ul>
      <p className="help-text">{care.stop}</p>
      <p className="help-text">Checked on {care.checked_on}. Sample mode sends nothing to anyone.</p>
    </Panel>
  );
}
