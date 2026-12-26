"use client";

import { useState } from "react";

import { TechnicalName } from "../../components/technical-name";
import { formatDateTime } from "../../lib/format";
import { laneName, serviceName } from "../../lib/names";
import { plainName } from "../../lib/producer";
import type { BusEventRecord } from "../../lib/types";
import { visibleRows } from "../../lib/visible-rows";

const TABLE_HEIGHT_PX = 440;
const ROW_HEIGHT_PX = 44;

/** The changes, newest first. Each row opens with a click, or with its button from the keyboard. */
export function EventTable({
  events,
  onOpen,
}: {
  events: BusEventRecord[];
  onOpen: (event: BusEventRecord) => void;
}) {
  const [scrollTop, setScrollTop] = useState(0);
  const view = visibleRows(events, scrollTop, { height: TABLE_HEIGHT_PX, rowHeight: ROW_HEIGHT_PX });
  return (
    <div
      className="table-wrap virtualized-table-wrap"
      tabIndex={0}
      aria-label="Scrollable protocol bus event table"
      style={{ maxHeight: `${TABLE_HEIGHT_PX}px` }}
      onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
    >
      <table className="data-table">
        <caption className="sr-only">
          Production events, with the kind of message each would be. Not the bus&apos;s own log.
        </caption>
        <thead>
          <tr>
            <th scope="col">Time</th>
            <th scope="col">Kind</th>
            <th scope="col">From</th>
            <th scope="col">Type</th>
            <th scope="col">Priority</th>
            <th scope="col">Production</th>
          </tr>
        </thead>
        <tbody>
          {view.topSpacerHeight > 0 && (
            <tr className="virtual-spacer" aria-hidden="true">
              <td colSpan={6} style={{ height: `${view.topSpacerHeight}px` }} />
            </tr>
          )}
          {view.rows.map((event) => (
            <tr key={event.id} className="clickable-row virtualized-row" onClick={() => onOpen(event)}>
              <td>
                <button type="button" className="row-button">
                  {formatDateTime(event.ts)}
                  <span className="sr-only">, {event.summary}</span>
                </button>
              </td>
              <td>
                {laneName(event.protocol)} <TechnicalName code={event.protocol} />
              </td>
              <td>
                {serviceName(event.producer)} <TechnicalName code={event.producer} />
              </td>
              <td>
                {plainName(event.message_type ?? "")} <TechnicalName code={event.message_type} />
              </td>
              <td>{plainName(event.priority)}</td>
              <td>
                {event.summary} <TechnicalName code={event.subject} />
              </td>
            </tr>
          ))}
          {view.bottomSpacerHeight > 0 && (
            <tr className="virtual-spacer" aria-hidden="true">
              <td colSpan={6} style={{ height: `${view.bottomSpacerHeight}px` }} />
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
