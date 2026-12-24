"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { OperatorAuthErrorAction } from "../../../components/operator-auth-error-action";
import { PageHeader } from "../../../components/page-header";
import { Panel } from "../../../components/panel";
import { EmptyState, MetricCard, StatusBadge, SystemMessage } from "../../../components/status";
import {
  approveStudioEstimate,
  getStudioProduction,
  getStudioRunState,
  getStudioStatusSheet,
  listStudioAssets,
  lockStudioBrief,
  reviewStudioRights,
  sendProducerMessage,
  startStudioProduction,
  studioAssetUrl,
  writeStudioScript,
  type StudioAsset,
  type StudioCreativePlan,
  type StudioProducerTurn,
  type StudioProductionDetail,
  type StudioRunState,
  type StudioStatusSheet,
} from "../../../lib/api-client";
import { operatorRecoveryMessage } from "../../../lib/operator-auth-error";
import {
  artDecisions,
  capUsedPercent,
  productionStatusLabel,
  productionStatusTone,
  shotVerdictTone,
  usd,
} from "../../../lib/studio";
import { useLoadData } from "../../../lib/use-load-data";

type ChatLine = { role: "user" | "assistant"; content: string };

const BRIEF_FIELDS: Array<[string, string]> = [
  ["logline", "Logline"],
  ["content_type", "Type"],
  ["platforms", "Platforms"],
  ["target_runtime_s", "Runtime (s)"],
  ["visual_style", "Look"],
  ["tone", "Tone"],
  ["audience", "Audience"],
];

const RUN_POLL_MS = 5_000;

function errorText(error: unknown, fallback: string): string {
  return operatorRecoveryMessage(error instanceof Error ? error.message : fallback);
}

function briefValue(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  if (Array.isArray(value)) {
    return value.map(String).join(", ");
  }
  return typeof value === "object" ? JSON.stringify(value) : String(value);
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

function ProductionDetail() {
  const params = useSearchParams();
  const productionId = params.get("id") ?? "";
  const [production, setProduction] = useState<StudioProductionDetail | null>(null);
  const [assets, setAssets] = useState<StudioAsset[]>([]);
  const [sheet, setSheet] = useState<StudioStatusSheet | null>(null);
  const [run, setRun] = useState<StudioRunState | null>(null);
  const [chat, setChat] = useState<ChatLine[]>([]);
  const [turn, setTurn] = useState<StudioProducerTurn | null>(null);
  const [message, setMessage] = useState("");
  const [cap, setCap] = useState("");
  const [overrideNote, setOverrideNote] = useState("");
  const [scriptStatus, setScriptStatus] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!productionId) {
      return;
    }
    try {
      const [detail, files, status] = await Promise.all([
        getStudioProduction(productionId),
        listStudioAssets(productionId).catch(() => []),
        getStudioStatusSheet(productionId).catch(() => null),
      ]);
      setProduction(detail);
      setAssets(files);
      setSheet(status);
      setLoadError(null);
      setCap((current) => current || (detail.cost_cap_usd ? String(detail.cost_cap_usd) : ""));
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Unable to load the production.");
    }
  }, [productionId]);

  useLoadData(reload, { key: productionId });

  const status = production?.status ?? "";
  const watching = status === "in_production" || run?.running === true;

  useEffect(() => {
    if (!productionId || !watching) {
      return;
    }
    let cancelled = false;
    const tick = async () => {
      try {
        const [state, latest] = await Promise.all([
          getStudioRunState(productionId),
          getStudioStatusSheet(productionId).catch(() => null),
        ]);
        if (cancelled) {
          return;
        }
        setRun(state);
        setSheet((current) => latest ?? current);
        if (!state.running) {
          await reload();
        }
      } catch {
        // A missed poll is retried on the next tick.
      }
    };
    void tick();
    const timer = window.setInterval(() => void tick(), RUN_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [productionId, watching, reload]);

  async function act(label: string, work: () => Promise<void>) {
    setBusy(label);
    setActionError(null);
    try {
      await work();
      await reload();
    } catch (error) {
      setActionError(errorText(error, "That step failed."));
    } finally {
      setBusy(null);
    }
  }

  const send = () =>
    act("producer", async () => {
      const text = message.trim();
      if (!text) {
        return;
      }
      const result = await sendProducerMessage(productionId, text, chat);
      setChat([...chat, { role: "user", content: text }, { role: "assistant", content: result.reply }]);
      setTurn(result);
      setMessage("");
    });

  const capValue = Number(cap);
  const capValid = cap.trim() !== "" && Number.isFinite(capValue) && capValue >= 0;

  if (!productionId) {
    return (
      <EmptyState title="No production selected">
        Pick one from <Link href="/productions">Productions</Link>.
      </EmptyState>
    );
  }

  if (loadError && !production) {
    return (
      <SystemMessage tone="critical" title="The production is unavailable">
        {loadError}
        <OperatorAuthErrorAction error={loadError} />
      </SystemMessage>
    );
  }

  if (!production) {
    return <p className="muted">Loading the production...</p>;
  }

  const rightsReview = production.metadata.rights_review as
    | { clear?: boolean; flags?: Array<{ name?: string; reason?: string }>; phrase_flags?: string[] }
    | undefined;
  const shots = production.scenes.flatMap((scene) => scene.shots.map((shot) => ({ ...shot, scene: scene.title })));
  const usedPercent = capUsedPercent(production.cost_actual_usd, production.cost_cap_usd);
  const inDraft = status === "draft";
  const creative = production.metadata.direction as StudioCreativePlan | undefined;
  const running = run?.running === true || busy === "produce";
  const waitingArt = status === "in_production" && !running ? artDecisions(production.metadata.pipeline) : [];

  const produce = (redoReferences: string[] = []) =>
    act("produce", async () => {
      await startStudioProduction(productionId, redoReferences);
      setRun((current) => (current ? { ...current, running: true } : current));
    });

  return (
    <>
      <PageHeader
        compact
        eyebrow="Production"
        title={production.title}
        description={`${production.tier} tier`}
        actions={
          <StatusBadge tone={productionStatusTone(status)}>{productionStatusLabel(status)}</StatusBadge>
        }
      />

      {actionError && (
        <SystemMessage tone="critical" title="That step did not finish">
          {actionError}
          <OperatorAuthErrorAction error={actionError} />
        </SystemMessage>
      )}

      {waitingArt.length > 0 && (
        <Panel
          title="Reference images need you"
          description="The Art Reviewer turned these down twice. No video is made until you choose."
        >
          <ul className="card-list" aria-label="Rejected references">
            {waitingArt.map((item) => (
              <li key={item.reference} className="info-card">
                <h3>
                  <a href={studioAssetUrl(productionId, item.asset_id)} target="_blank" rel="noreferrer">
                    {item.reference.replace(":", ": ")}
                  </a>
                </h3>
                <ul>
                  {item.issues.map((issue) => (
                    <li key={issue}>{issue}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
          <div className="inline-actions" style={{ marginTop: "0.75rem" }}>
            <button
              type="button"
              className="primary-button"
              disabled={busy !== null}
              onClick={() => void produce(waitingArt.map((item) => item.reference))}
            >
              Make new versions
            </button>
            <button type="button" className="secondary-button" disabled={busy !== null} onClick={() => void produce()}>
              Continue with these
            </button>
          </div>
        </Panel>
      )}

      <Panel title="Cost">
        <div className="kpi-grid" aria-label="Production cost">
          <MetricCard label="Estimate" value={usd(production.cost_estimate_usd)} />
          <MetricCard label="Approved cap" value={usd(production.cost_cap_usd)} />
          <MetricCard
            label="Spent"
            value={usd(production.cost_actual_usd)}
            tone={usedPercent !== null && usedPercent >= 90 ? "warning" : "neutral"}
            detail={usedPercent === null ? undefined : `${usedPercent}% of the cap`}
          />
        </div>
        {usedPercent !== null && (
          <progress className="studio-cost-meter" max={100} value={usedPercent} aria-label="Share of the cap spent" />
        )}
      </Panel>

      {sheet && (
        <Panel title="Status sheet" description="What each AI agent reads before it starts a job.">
          <p>
            <strong>Now:</strong> {sheet.stage}
          </p>
          <SheetList title="Decided" items={sheet.decided} />
          <SheetList title="Done so far" items={sheet.done} />
          <SheetList title="Open notes" items={sheet.open.map((item) => `${item.by}: ${item.note}`)} />
          <SheetList title="Next" items={sheet.next} />
        </Panel>
      )}

      <Panel title="Producer" description="Describe the idea. The Producer asks what it needs and fills in the brief.">
        {chat.length === 0 && inDraft && <p className="muted">Start with the idea in a sentence or two.</p>}
        <ol className="studio-chat" aria-label="Producer conversation">
          {chat.map((line, index) => (
            <li key={index} className={`studio-chat-${line.role}`}>
              <strong>{line.role === "user" ? "You" : "Producer"}:</strong> {line.content}
            </li>
          ))}
        </ol>
        {turn && turn.questions.length > 0 && (
          <ul aria-label="Open questions">
            {turn.questions.map((question, index) => (
              <li key={index}>{String((question as { question?: string }).question ?? JSON.stringify(question))}</li>
            ))}
          </ul>
        )}
        {inDraft && (
          <form
            className="inline-actions"
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            <label htmlFor="producer-message" className="sr-only">
              Message to the Producer
            </label>
            <textarea
              id="producer-message"
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              rows={3}
              maxLength={4000}
            />
            <button type="submit" className="primary-button" disabled={busy !== null || !message.trim()}>
              {busy === "producer" ? "Thinking..." : "Send"}
            </button>
          </form>
        )}
      </Panel>

      <Panel title="Brief">
        <dl className="card-meta">
          {BRIEF_FIELDS.map(([key, label]) => (
            <div key={key}>
              <dt>{label}</dt>
              <dd>{briefValue(production.brief[key])}</dd>
            </div>
          ))}
        </dl>
        {turn && turn.brief_issues.length > 0 && (
          <SystemMessage tone="warning" title="Still missing from the brief">
            <ul>
              {turn.brief_issues.map((issue) => (
                <li key={issue}>{issue}</li>
              ))}
            </ul>
          </SystemMessage>
        )}
        {inDraft && (
          <>
            <h3>Rights check</h3>
            {rightsReview ? (
              rightsReview.clear ? (
                <p>
                  <StatusBadge tone="healthy">Clear</StatusBadge> No real people, brands or copyrighted work found.
                </p>
              ) : (
                <SystemMessage tone="warning" title="The rights check found problems">
                  <ul>
                    {(rightsReview.flags ?? []).map((flag, index) => (
                      <li key={index}>
                        {flag.name}: {flag.reason}
                      </li>
                    ))}
                    {(rightsReview.phrase_flags ?? []).map((flag) => (
                      <li key={flag}>{flag}</li>
                    ))}
                  </ul>
                </SystemMessage>
              )
            ) : (
              <p className="muted">Run the rights check before locking the brief.</p>
            )}
            <div className="inline-actions">
              <button
                type="button"
                className="secondary-button"
                disabled={busy !== null}
                onClick={() => void act("rights", async () => void (await reviewStudioRights(productionId)))}
              >
                {busy === "rights" ? "Checking..." : "Run rights check"}
              </button>
            </div>
            <h3>Lock the brief</h3>
            <div className="inline-actions">
              <label htmlFor="cost-cap">Spend cap (USD)</label>
              <input
                id="cost-cap"
                type="number"
                min={0}
                step="0.01"
                value={cap}
                onChange={(event) => setCap(event.target.value)}
              />
              {rightsReview && !rightsReview.clear && (
                <>
                  <label htmlFor="rights-override">Sign-off note</label>
                  <input
                    id="rights-override"
                    value={overrideNote}
                    onChange={(event) => setOverrideNote(event.target.value)}
                    placeholder="Why this is fine to make"
                    maxLength={2000}
                  />
                </>
              )}
              <button
                type="button"
                className="primary-button"
                disabled={busy !== null || !capValid}
                onClick={() =>
                  void act("lock", async () => void (await lockStudioBrief(productionId, capValue, overrideNote.trim())))
                }
              >
                {busy === "lock" ? "Locking..." : "Lock brief and cap"}
              </button>
            </div>
          </>
        )}
      </Panel>

      {creative && (creative.plan || creative.style_guide || creative.set_aside) && (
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
              <dl className="card-meta">
                {(["palette", "lighting", "camera", "texture"] as const).map((key) => (
                  <div key={key}>
                    <dt>{key[0].toUpperCase() + key.slice(1)}</dt>
                    <dd>{creative.style_guide?.[key] || "-"}</dd>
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
      )}

      <Panel title="Script and shot board">
        {status === "brief_locked" && (
          <div className="inline-actions">
            <button
              type="button"
              className="primary-button"
              disabled={busy !== null}
              onClick={() =>
                void act("script", async () => {
                  const result = await writeStudioScript(productionId);
                  setScriptStatus(String(result.status ?? ""));
                })
              }
            >
              {busy === "script" ? "Writing..." : shots.length ? "Rewrite script" : "Write script and storyboard"}
            </button>
            {shots.length > 0 && (
              <>
                <label htmlFor="estimate-cap">Approved cap (USD)</label>
                <input
                  id="estimate-cap"
                  type="number"
                  min={0}
                  step="0.01"
                  value={cap}
                  onChange={(event) => setCap(event.target.value)}
                />
                <button
                  type="button"
                  className="secondary-button"
                  disabled={busy !== null || !capValid || capValue <= 0}
                  onClick={() => void act("approve", async () => void (await approveStudioEstimate(productionId, capValue)))}
                >
                  Approve estimate
                </button>
                <button
                  type="button"
                  className="primary-button"
                  disabled={busy !== null}
                  onClick={() => void produce()}
                >
                  {busy === "produce" ? "Starting..." : "Make it"}
                </button>
              </>
            )}
          </div>
        )}
        {scriptStatus && scriptStatus !== "ready" && (
          <SystemMessage tone="warning" title="The script needs a decision">
            {scriptStatus === "needs_approval" && "The shot list costs more than the cap. Raise the cap or shorten it."}
            {scriptStatus === "needs_revision" && "The Script Editor sent it back. Rewrite it."}
            {scriptStatus === "rights_blocked" && "The rights check flagged the script. Rewrite it."}
          </SystemMessage>
        )}
        {shots.length === 0 ? (
          <p className="muted">No shots yet. They appear once the script is written.</p>
        ) : (
          <table className="studio-shot-board">
            <thead>
              <tr>
                <th scope="col">Shot</th>
                <th scope="col">Scene</th>
                <th scope="col">What we see</th>
                <th scope="col">Length</th>
                <th scope="col">Status</th>
                <th scope="col">QC</th>
              </tr>
            </thead>
            <tbody>
              {shots.map((shot) => (
                <tr key={shot.id}>
                  <td>{shot.id}</td>
                  <td>{shot.scene}</td>
                  <td>
                    {shot.description}
                    {shot.dialogue && <em> &ldquo;{shot.dialogue}&rdquo;</em>}
                    {shot.narration && <em> Narrator: &ldquo;{shot.narration}&rdquo;</em>}
                  </td>
                  <td>{shot.duration_s ? `${shot.duration_s}s` : "-"}</td>
                  <td>{shot.status}</td>
                  <td>
                    {shot.metadata.qc ? (
                      <StatusBadge tone={shotVerdictTone(shot.metadata.qc.verdict)}>
                        {shot.metadata.qc.verdict}
                        {typeof shot.metadata.qc.overall === "number" ? ` ${shot.metadata.qc.overall}/10` : ""}
                      </StatusBadge>
                    ) : (
                      "-"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>

      {(watching || run) && (
        <Panel title="Production run">
          <p aria-live="polite">
            {run?.running ? "The studio is working. This page checks every few seconds." : "The run has stopped."}
          </p>
          <dl className="card-meta">
            <div>
              <dt>Pipeline</dt>
              <dd>{run?.pipeline.status ?? "-"}</dd>
            </div>
            <div>
              <dt>Quality check</dt>
              <dd>{run?.qc.status ?? "-"}</dd>
            </div>
            <div>
              <dt>Render</dt>
              <dd>{run?.render.status ?? "-"}</dd>
            </div>
          </dl>
          {status === "in_review" && <Link href="/screening">Open the screening room</Link>}
        </Panel>
      )}

      <Panel title="Asset library">
        {assets.length === 0 ? (
          <p className="muted">Nothing generated yet.</p>
        ) : (
          <ul className="card-list" aria-label="Assets">
            {assets.map((asset) => (
              <li key={asset.asset_id} className="info-card">
                <div className="panel-title-row">
                  <h3>
                    <a href={studioAssetUrl(productionId, asset.asset_id)} target="_blank" rel="noreferrer">
                      {asset.kind} {asset.role}
                      {asset.shot_id ? ` (${asset.shot_id})` : ""}
                    </a>
                  </h3>
                  <span className="muted">{usd(asset.cost_usd)}</span>
                </div>
                <p className="muted">
                  {[asset.provider, asset.model].filter(Boolean).join(" / ") || "no provider"}
                  {asset.duration_s ? `, ${asset.duration_s}s` : ""}
                </p>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </>
  );
}

export default function ProductionDetailPage() {
  return (
    <div className="page shell-page">
      <Suspense fallback={<p className="muted">Loading the production...</p>}>
        <ProductionDetail />
      </Suspense>
    </div>
  );
}
