import { Panel } from "../../components/panel";
import { StatusBadge } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import type { OperationsAgentsSnapshot } from "../../lib/types";
import type { useLiveStream } from "../../lib/use-live-stream";

const PARTS = [
  { flag: "redis_ready", name: "Live-update store", code: "redis", good: "Healthy", missing: "critical" },
  { flag: "db_ready", name: "Database", code: "postgres", good: "Ready", missing: "critical" },
  { flag: "protocol_ready", name: "Message checks", code: "protocol_ready", good: "Ready", missing: "warning" },
] as const;

/** Whether the services the crew works with are up, and how this page hears from them. */
export function ServicesPanel({
  snapshot,
  stream,
}: {
  snapshot: OperationsAgentsSnapshot | null;
  stream: ReturnType<typeof useLiveStream>;
}) {
  const live = stream.transportMode === "stream";
  return (
    <Panel title="Services">
      {snapshot && (
        <div role="alert">
          {!snapshot.runtime.protocol_ready && (
            <p className="warning-box">
              Message checks are unavailable, so messages between services are not checked.
            </p>
          )}
          {!snapshot.runtime.redis_ready && (
            <p className="warning-box">
              The live-update store does not answer, so pages hear of changes later than usual.
            </p>
          )}
          {!snapshot.runtime.db_ready && (
            <p className="error-box">
              The database does not answer, so no production can be worked on until it is back.
            </p>
          )}
        </div>
      )}
      <ul className="summary-list">
        {PARTS.map(({ flag, name, code, good, missing }) => {
          const ready = snapshot?.runtime[flag];
          return (
            <li key={flag}>
              <strong>
                {name} <TechnicalName code={code} />
              </strong>
              <StatusBadge tone={ready ? "healthy" : missing}>{ready ? good : "Unavailable"}</StatusBadge>
            </li>
          );
        })}
        <li>
          <strong>How this page is kept up to date</strong>
          <StatusBadge tone={live ? "healthy" : "warning"}>{live ? "Live" : "Asks every 2 s"}</StatusBadge>
        </li>
        <li>
          <strong>Live messages</strong>
          <span>{stream.eventsSeen}</span>
        </li>
        <li>
          <strong>Lost connections</strong>
          <span>{stream.errors > 0 ? stream.errors : "—"}</span>
        </li>
        <li>
          <strong>Times asked</strong>
          <span>{stream.polls > 0 ? stream.polls : "—"}</span>
        </li>
      </ul>
    </Panel>
  );
}
