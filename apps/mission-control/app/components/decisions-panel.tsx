"use client";

import { useRef, useState } from "react";
import Link from "next/link";

import {
  checkDecisions,
  exportDecisions,
  listDecisions,
  toDisplayError,
  type DecisionCheck,
} from "../lib/api-client";
import { byWhom, moreAbout, original, whatHappened, type Decision } from "../lib/decisions";
import { triggerDownload } from "../lib/export";
import { formatDateTime } from "../lib/format";
import { useLoadData } from "../lib/use-load-data";
import { useProductions } from "../lib/use-productions";
import { Panel } from "./panel";
import { EmptyState, StatusBadge, SystemMessage } from "./status";
import { TechnicalName } from "./technical-name";

const reason = (error: unknown): string => toDisplayError(error).whatHappened;

function CheckResult({ check }: { check: DecisionCheck }) {
  if (check.state === "not_verified") {
    return (
      <SystemMessage tone="critical" title="Not verified: this log was changed or is not whole">
        <ul>
          {check.problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      </SystemMessage>
    );
  }
  return (
    <p className="muted decision-check">
      <StatusBadge tone={check.state === "verified" ? "healthy" : "neutral"}>
        {check.state === "verified" ? "Verified" : "Nothing to verify yet"}
      </StatusBadge>{" "}
      {check.state === "verified" &&
        `All ${check.entries} entries are as they were written, and none is missing. Seal ${check.seal_id}.`}
      {check.notes.map((note) => ` Note: ${note}.`)}
    </p>
  );
}

function DecisionItem({ entry }: { entry: Decision }) {
  const decision = original(entry);
  const title = typeof decision.detail.title === "string" ? decision.detail.title : "";
  const more = moreAbout(decision);
  return (
    <li className="audit-entry decision-entry">
      <div className="audit-entry-header">
        <span className="audit-entry-title">
          {whatHappened(decision)}, {byWhom(decision)}
        </span>
        <time className="audit-entry-ts muted" dateTime={decision.at}>
          {formatDateTime(decision.at)}
        </time>
      </div>
      <p className="audit-entry-detail muted">
        {decision.production_id ? (
          <Link href={`/productions/detail?id=${encodeURIComponent(decision.production_id)}`}>
            {title || "Open production"}
          </Link>
        ) : null}
        {decision.production_id && " · "}
        {more && `${more} · `}
        Entry {entry.seq}
        {entry !== decision && ", from a restored backup"}
        <TechnicalName code={decision.key_id} />
      </p>
    </li>
  );
}

/** The studio's own log of decisions: which key approved each dollar and each film. */
export function DecisionsPanel() {
  const [entries, setEntries] = useState<Decision[] | null>(null);
  const [next, setNext] = useState<number | null>(null);
  const [check, setCheck] = useState<DecisionCheck | null>(null);
  const [productionId, setProductionId] = useState("");
  const [words, setWords] = useState("");
  const { productions, total } = useProductions({ query: words });
  const [chosen, setChosen] = useState<{ production_id: string; title: string } | null>(null);
  // The chosen one stays in the list when a search does not find it.
  const choices =
    chosen && !productions.some((film) => film.production_id === chosen.production_id)
      ? [chosen, ...productions]
      : productions;
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(true);
  // An answer for a production that is no longer chosen must not replace the newer one.
  const latest = useRef(0);

  async function load() {
    const mine = ++latest.current;
    setBusy(true);
    setProblem("");
    const [page, checked] = await Promise.allSettled([listDecisions({ productionId }), checkDecisions()]);
    if (mine !== latest.current) return;
    setCheck(checked.status === "fulfilled" ? checked.value : null);
    if (page.status === "fulfilled") {
      setEntries(page.value.entries);
      setNext(page.value.next_before);
    }
    const failed = [page, checked].find((part) => part.status === "rejected");
    if (failed) setProblem(reason(failed.reason));
    setBusy(false);
  }
  useLoadData(load, { key: productionId });

  async function during(work: () => Promise<void>) {
    setBusy(true);
    setProblem("");
    try {
      await work();
    } catch (error) {
      setProblem(reason(error));
    } finally {
      setBusy(false);
    }
  }

  const showOlder = () =>
    during(async () => {
      const mine = latest.current;
      const page = await listDecisions({ productionId, before: next ?? undefined });
      if (mine !== latest.current) return;
      setEntries((shown) => [...(shown ?? []), ...page.entries]);
      setNext(page.next_before);
    });

  const saveExport = () =>
    during(async () => {
      triggerDownload(await exportDecisions(), `thestudio-activity-log-${new Date().toISOString().slice(0, 10)}.jsonl`);
    });

  return (
    <Panel
      title="Who approved what"
      description="Every approval, stop, clean-up, backup and key change, and the key it was made with. The log proves which key was used, not which person used it."
      actions={
        <>
          <button type="button" className="secondary-button" onClick={() => void load()} disabled={busy}>
            {busy ? "Checking…" : "Check again"}
          </button>
          <button type="button" className="secondary-button" onClick={() => void saveExport()} disabled={busy}>
            Export signed log
          </button>
        </>
      }
    >
      {problem && (
        <SystemMessage tone="critical" title="The log of decisions could not be read">
          {problem}
        </SystemMessage>
      )}
      {check && <CheckResult check={check} />}
      <div className="history-filters">
        <label>
          Production{" "}
          <select
            value={productionId}
            onChange={(event) => {
              setProductionId(event.target.value);
              setChosen(choices.find((film) => film.production_id === event.target.value) ?? null);
            }}
          >
            <option value="">All productions and the studio</option>
            {choices.map((film) => (
              <option key={film.production_id} value={film.production_id}>
                {film.title}
              </option>
            ))}
          </select>
        </label>
        {(total > productions.length || words) && (
          <input
            type="search"
            className="table-search"
            placeholder={`Find one of ${words ? "them" : total}`}
            aria-label="Find a production in the list"
            value={words}
            maxLength={200}
            onChange={(event) => setWords(event.target.value)}
          />
        )}
      </div>
      {entries?.length === 0 && (
        <EmptyState title="No decisions here yet" compact>
          Lock a brief or start a production, and it is listed here with the key that approved it.
        </EmptyState>
      )}
      {entries && entries.length > 0 && (
        <ol className="audit-log-list" aria-label="Decisions" aria-busy={busy}>
          {entries.map((entry) => (
            <DecisionItem key={entry.seq} entry={entry} />
          ))}
        </ol>
      )}
      {next !== null && (
        <div className="pagination-bar">
          <button type="button" className="secondary-button" onClick={() => void showOlder()} disabled={busy}>
            Show older
          </button>
        </div>
      )}
    </Panel>
  );
}
