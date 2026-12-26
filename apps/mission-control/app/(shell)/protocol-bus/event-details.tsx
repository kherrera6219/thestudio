import { Panel } from "../../components/panel";
import { formatDateTime } from "../../lib/format";
import { laneName, serviceName } from "../../lib/names";
import { plainName } from "../../lib/producer";
import type { BusEventRecord } from "../../lib/types";

const state = (value: unknown): string => (typeof value === "string" && value ? plainName(value) : "—");

/** One message in words, with the message itself for someone who looks into a problem. */
export function EventDetails({ event, onClose }: { event: BusEventRecord; onClose: () => void }) {
  const { previous_state: before, new_state: after } = event.payload ?? {};
  return (
    <Panel
      title="The message"
      actions={
        <button type="button" className="secondary-button" onClick={onClose}>
          Close
        </button>
      }
    >
      <ul className="summary-list">
        <li><strong>About</strong><span>{event.summary}</span></li>
        <li><strong>What happened</strong><span>{plainName(event.message_type ?? "")}</span></li>
        <li><strong>When</strong><span>{formatDateTime(event.ts)}</span></li>
        <li><strong>From</strong><span>{serviceName(event.producer)}</span></li>
        <li><strong>Kind of message</strong><span>{laneName(event.protocol)}</span></li>
        {Boolean(before || after) && (
          <li><strong>Change</strong><span>{state(before)} → {state(after)}</span></li>
        )}
      </ul>
      <details className="message-source">
        <summary>The message as it was sent</summary>
        <div className="code-block">
          <pre>{JSON.stringify(event.payload ?? {}, null, 2)}</pre>
        </div>
      </details>
    </Panel>
  );
}
