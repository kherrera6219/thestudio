"use client";

import Link from "next/link";
import { useRef, useState } from "react";

import { CopyId } from "../../components/copy-id";
import { PageHeader } from "../../components/page-header";
import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage, type StatusTone } from "../../components/status";
import { getStudioHealth, getStudioProduction } from "../../lib/api-client";
import { electronPcHealth, type PcHealth } from "../../lib/electron-bridge";
import { formatAge, formatDateTime } from "../../lib/format";
import { AREAS, attentionList, healthItems, studioAway, type HealthItem, type StudioAnswer } from "../../lib/health";
import { useIsElectron } from "../../lib/use-is-electron";
import { useLoadData } from "../../lib/use-load-data";

// With the longest wait for an answer, a part that stopped is named within half a minute.
const POLL_MS = 10_000;

const BADGES: Record<HealthItem["state"], { tone: StatusTone; words: string }> = {
  critical: { tone: "critical", words: "Act now" },
  warning: { tone: "warning", words: "Look at this" },
  unknown: { tone: "neutral", words: "Can't tell" },
  ok: { tone: "healthy", words: "Fine" },
};

function Badge({ state }: { state: HealthItem["state"] }) {
  const { tone, words } = BADGES[state];
  return <StatusBadge tone={tone}>{words}</StatusBadge>;
}

/** Where the person can do what `fix` says, when that is in the console. */
function placeOf(one: HealthItem): { href: string; label: string } | null {
  if (one.production_id) return { href: `/productions/detail?id=${encodeURIComponent(one.production_id)}`, label: "Open the film" };
  if (one.area === "backups" || one.id === "disk" || one.id === "errors") return { href: "/settings", label: "Open Settings" };
  return null;
}

/** What `since` is the time of. */
function sinceWords({ id, area }: HealthItem): string {
  if (id === "errors") return "Last one:";
  return area === "backups" ? "Last good one:" : "Since";
}

function Attention({ one, title, now }: { one: HealthItem; title?: string; now: number }) {
  const place = placeOf(one);
  const references = one.references ?? (one.request_id ? [one.request_id] : []);
  return (
    <li className={`info-card ${one.state === "critical" ? "alert-critical" : "alert-medium"}`}>
      <div className="panel-title-row health-title">
        <h3>{one.title}</h3>
        <Badge state={one.state} />
      </div>
      <p>
        {title && <strong>{title}. </strong>}
        {one.detail}
      </p>
      {one.fix && (
        <p>
          <strong>What to do:</strong> {one.fix}
        </p>
      )}
      {one.since && (
        <p className="muted">
          {sinceWords(one)} {formatDateTime(one.since)} ({formatAge(one.since, now)})
        </p>
      )}
      {references.length > 0 && (
        <p className="health-references">
          {references.length === 1 ? "Reference:" : "Newest references:"}{" "}
          {references.map((reference) => (
            <CopyId key={reference} id={reference} />
          ))}
        </p>
      )}
      {place && (
        <Link href={place.href} className="secondary-button shell-link-button">
          {place.label}
        </Link>
      )}
    </li>
  );
}

/** The titles of the films that are named here. The studio's answer holds only their ids. */
function useTitles() {
  const [titles, setTitles] = useState<Record<string, string>>({});
  const asked = useRef(new Set<string>());
  const look = (items: HealthItem[]) => {
    for (const { production_id: id } of items) {
      if (!id || asked.current.has(id)) continue;
      asked.current.add(id);
      // Without its title, the film can still be opened.
      getStudioProduction(id).then(
        ({ title }) => setTitles((known) => ({ ...known, [id]: title })),
        () => asked.current.delete(id),
      );
    }
  };
  return { titles, look };
}

export default function HealthPage() {
  const inDesktopApp = useIsElectron();
  const [studio, setStudio] = useState<StudioAnswer | null>(null);
  // null: not known yet, or a browser, which can't look.
  const [pc, setPc] = useState<PcHealth | null>(null);
  const [checkedAt, setCheckedAt] = useState<number | null>(null);
  const [checking, setChecking] = useState(false);
  const { titles, look } = useTitles();

  // The two are asked side by side: a studio that hangs does not hold Docker's answer back.
  const askStudio = useRef<Promise<void> | null>(null);
  const askPc = useRef<Promise<void> | null>(null);

  async function check() {
    askPc.current ??= electronPcHealth()
      .then(setPc, () => setPc(null))
      .finally(() => (askPc.current = null));
    askStudio.current ??= getStudioHealth()
      .then(
        (answer) => {
          setStudio({ items: answer.items });
          look(answer.items);
        },
        (error: unknown) => setStudio(studioAway(error)),
      )
      .then(() => setCheckedAt(Date.now()))
      .finally(() => (askStudio.current = null));
    await Promise.all([askPc.current, askStudio.current]);
  }

  async function checkNow() {
    setChecking(true);
    await check();
    setChecking(false);
  }

  useLoadData(check, { intervalMs: POLL_MS });

  const items = studio ? healthItems(studio, pc) : [];
  const attention = attentionList(items);
  const now = checkedAt ?? 0;
  const away = studio !== null && "away" in studio;

  return (
    <div className="page shell-page">
      <PageHeader
        title="Health"
        description="What is running, what is wrong, and what to do about it."
        actions={
          <button type="button" className="secondary-button" disabled={checking} onClick={() => void checkNow()}>
            {checking ? "Checking…" : "Check now"}
          </button>
        }
      />

      <Panel title="Needs attention">
        <div aria-live="polite">
          {studio === null && <p className="muted">Looking at every part of the studio…</p>}
          {studio !== null && attention.length === 0 && (
            <SystemMessage tone="success" title="Everything is all right">
              Nothing needs you. This page looks again every 10 seconds.
            </SystemMessage>
          )}
          {attention.length > 0 && (
            <p>{attention.length === 1 ? "One thing needs you." : `${attention.length} things need you.`}</p>
          )}
        </div>
        {attention.length > 0 && (
          <ul className="card-list" aria-label="Needs attention">
            {attention.map((one) => (
              <Attention key={one.id} one={one} title={one.production_id && titles[one.production_id]} now={now} />
            ))}
          </ul>
        )}
        {checkedAt !== null && <p className="muted health-checked">Checked at {new Date(checkedAt).toLocaleTimeString()}.</p>}
      </Panel>

      {studio !== null && (
        <Panel title="All checks">
          {away && (
            <p className="muted">
              Backups, work, spending and errors are checked by the studio itself. They come back when it answers.
            </p>
          )}
          {!inDesktopApp && !away && (
            <p className="muted">
              In a browser, this page knows only what the studio tells it. If the whole studio stops, theStudio&apos;s own
              window on its PC names the part.
            </p>
          )}
          {AREAS.map(({ area, title }) => {
            const found = items.filter((one) => one.area === area && one.id !== "studio");
            return found.length === 0 ? null : (
              <section key={area} className="health-area" aria-label={title}>
                <h3>{title}</h3>
                <ul>
                  {found.map((one) => (
                    <li key={one.id}>
                      <Badge state={one.state} />
                      <div>
                        <strong>{one.title}</strong>
                        <span className="muted">{one.detail}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}
        </Panel>
      )}
    </div>
  );
}
