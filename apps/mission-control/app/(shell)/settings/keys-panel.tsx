"use client";

import { useMemo, useState } from "react";

import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import { formatDateTime } from "../../lib/format";
import { modelName, providerName } from "../../lib/names";
import { KEY_BADGES, matchingRows, type KeyRow } from "./key-rows";

const oneLine = { overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" } as const;

/** Every key with its state. Nothing here changes one: Configure opens the form below. */
export function KeysPanel({
  rows,
  selectedId,
  loadError,
  problem,
  onRefresh,
  onConfigure,
}: {
  rows: KeyRow[];
  selectedId: string;
  loadError: string | null;
  problem: string | null;
  onRefresh: () => void;
  onConfigure: (slotId: string) => void;
}) {
  const [search, setSearch] = useState("");
  const shown = useMemo(() => matchingRows(rows, search), [rows, search]);
  // Until a key is saved, there is nothing to put in these columns.
  const withDates = rows.some((row) => row.maskedPreview ?? row.lastRotatedAt ?? row.expiresAt);
  const widths = withDates
    ? ["28%", "10%", "16%", "10%", "14%", "10%", "10%", "12%"]
    : ["28%", "10%", "16%", "10%", "12%"];

  return (
    <Panel
      title="API keys"
      actions={
        <button type="button" className="secondary-button" onClick={onRefresh}>
          Refresh
        </button>
      }
    >
      {loadError && (
        <SystemMessage tone="critical" title="The list of keys could not be loaded">
          {loadError}
        </SystemMessage>
      )}
      {problem && (
        <SystemMessage tone="warning" title="Some saved keys can't be used">
          {problem}
        </SystemMessage>
      )}
      <p className="help-text">
        Keys are saved locked on the computer that runs the studio, and are never shown again. Click{" "}
        <strong>Configure</strong> on any row to set or change a key.
      </p>

      <input
        type="search"
        className="table-search"
        placeholder="Find a key by role, provider, or model…"
        aria-label="Find a key"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        style={{ width: "100%", marginBottom: "10px" }}
      />

      <div
        className="table-wrap"
        tabIndex={0}
        aria-label="Scrollable table of API keys"
        style={{ overflowX: "auto", width: "100%" }}
      >
        <table className="data-table" style={{ tableLayout: "fixed", width: "100%", minWidth: "700px" }}>
          <caption className="sr-only">The key of every role and service.</caption>
          <colgroup>
            {widths.map((width, index) => (
              <col key={`${width}-${index}`} style={{ width }} />
            ))}
          </colgroup>
          <thead>
            <tr>
              <th scope="col">Key</th>
              <th scope="col">Provider</th>
              <th scope="col">Model</th>
              <th scope="col">Status</th>
              {withDates && <th scope="col">Starts with</th>}
              {withDates && <th scope="col">Last changed</th>}
              {withDates && <th scope="col">Change by</th>}
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <Row
                key={row.slotId}
                row={row}
                selected={row.slotId === selectedId}
                withDates={withDates}
                onConfigure={() => onConfigure(row.slotId)}
              />
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function Row({
  row,
  selected,
  withDates,
  onConfigure,
}: {
  row: KeyRow;
  selected: boolean;
  withDates: boolean;
  onConfigure: () => void;
}) {
  const badge = KEY_BADGES[row.status];
  return (
    <tr style={selected ? { background: "var(--color-background-secondary)" } : undefined}>
      <td style={oneLine}>
        {row.name} <TechnicalName code={row.slotId} />
      </td>
      <td>
        {providerName(row.provider)} <TechnicalName code={row.provider} />
      </td>
      <td style={oneLine}>
        {modelName(row.model)} <TechnicalName code={row.model} />
      </td>
      <td>
        <StatusBadge tone={badge.tone}>{badge.words}</StatusBadge>
      </td>
      {withDates && (
        <td style={{ ...oneLine, fontFamily: "monospace", fontSize: "12px" }}>{row.maskedPreview ?? "—"}</td>
      )}
      {withDates && (
        <td style={{ fontSize: "12px" }}>{row.lastRotatedAt ? formatDateTime(row.lastRotatedAt) : "—"}</td>
      )}
      {withDates && <td style={{ fontSize: "12px" }}>{row.expiresAt ? formatDateTime(row.expiresAt) : "—"}</td>}
      <td>
        <button type="button" id={`configure-${row.slotId}`} className="secondary-button" onClick={onConfigure}>
          Configure <span className="sr-only">the {row.name}</span>
        </button>
      </td>
    </tr>
  );
}
