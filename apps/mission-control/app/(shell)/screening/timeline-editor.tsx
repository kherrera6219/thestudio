"use client";

import { useEffect, useId, useRef, useState } from "react";

import { ExportForEditors } from "../../components/export-for-editors";
import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import {
  cutStudioFilmAgain,
  errorWords,
  getStudioProduction,
  getStudioTimeline,
  repairStudioShot,
  type StudioTimeline,
  type StudioTimelineRow,
} from "../../lib/api-client";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";
import { canMove, filmLength, move, TRANSITIONS, trim, withNewClip } from "../../lib/timeline";
import { RepairForm } from "./repair-form";
import { TimelinePreview } from "./timeline-preview";

const POLL_MS = 3_000;
const EDIT_WORDS =
  "Change the order, the lengths and how the shots follow each other. Nothing is filmed again, so a new cut costs nothing.";
const pause = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

/** Wait until nothing works on the film any more. Null when the page was left. */
async function untilIdle(productionId: string, open: () => boolean) {
  while (open()) {
    await pause(POLL_MS);
    const film = await getStudioProduction(productionId).catch(() => null);
    if (film && !film.running_job) return film;
  }
  return null;
}

/** Wait for the new cut; the problem when the film could not be cut. */
async function untilCut(productionId: string, open: () => boolean): Promise<string | null> {
  const film = await untilIdle(productionId, open);
  const report = film?.metadata.render as { status?: string; error?: string } | undefined;
  if (report?.status === "failed") return report.error ?? "The film could not be cut.";
  return report?.status === "failed_technical_check"
    ? "The new cut did not pass the technical check. Its notes stand beside it above."
    : null;
}

/** Order, trims, takes, transitions and the music of a finished cut. Cutting it again is free. */
export function TimelineEditor({
  productionId,
  title,
  onCut,
}: {
  productionId: string;
  title: string;
  /** There is a new cut to watch. */
  onCut: () => Promise<void>;
}) {
  const [timeline, setTimeline] = useState<StudioTimeline | null>(null);
  const [rows, setRows] = useState<StudioTimelineRow[]>([]);
  const [level, setLevel] = useState(0);
  const [duck, setDuck] = useState(true);
  const [cutting, setCutting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewing, setPreviewing] = useState(false);

  function show(loaded: StudioTimeline) {
    setTimeline(loaded);
    setRows(loaded.items);
    setLevel(loaded.music.level_db);
    setDuck(loaded.music.duck);
  }

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    getStudioTimeline(productionId)
      .then((loaded) => {
        if (alive.current) show(loaded);
      })
      // A film without a cut has no timeline yet.
      .catch(() => undefined);
    return () => {
      alive.current = false;
    };
  }, [productionId]);

  if (!timeline || rows.length === 0) return null;

  async function cut(wanted: StudioTimelineRow[]) {
    setCutting(true);
    setPreviewing(false);
    setError(null);
    try {
      await cutStudioFilmAgain(productionId, wanted, { level_db: level, duck });
      const problem = await untilCut(productionId, () => alive.current);
      if (!alive.current) return;
      setError(problem);
      show(await getStudioTimeline(productionId));
      await onCut();
    } catch (cause) {
      setError(operatorRecoveryMessage(errorWords(cause, "The film could not be cut again.")));
    } finally {
      setCutting(false);
    }
  }

  /** Order the change and take the new clip into the rows, beside what was changed by hand. */
  async function repair(row: StudioTimelineRow, instruction: string) {
    setCutting(true);
    setError(null);
    try {
      await repairStudioShot(productionId, row.shot_id, instruction);
      const film = await untilIdle(productionId, () => alive.current);
      if (!alive.current) return;
      if (film?.step_problem?.kind === "repair") throw new Error(film.step_problem.error);
      const fresh = (await getStudioTimeline(productionId)).items.find((one) => one.shot_id === row.shot_id);
      // A new list, so the film can be cut again even when nothing else changed.
      if (fresh) setRows((now) => now.map((old) => (old.shot_id === fresh.shot_id ? withNewClip(old, fresh) : old)));
    } catch (cause) {
      setError(operatorRecoveryMessage(errorWords(cause, "The clip could not be changed.")));
    } finally {
      setCutting(false);
    }
  }

  const change = (index: number, row: StudioTimelineRow) => setRows(rows.map((old, n) => (n === index ? row : old)));
  const { music, editable } = timeline;
  const locked = cutting || !editable;
  const touched = rows !== timeline.items || level !== music.level_db || duck !== music.duck;
  return (
    <Panel
      title="Edit the cut"
      description={editable ? EDIT_WORDS : "The cut of a film that is delivered or stopped stays as it is."}
    >
      <ol className="timeline-rows" aria-label="Shots of the cut">
        {rows.map((row, index) => (
          <Row
            key={row.shot_id}
            row={row}
            number={index + 1}
            locked={locked}
            up={canMove(rows, index, -1) ? () => setRows(move(rows, index, -1)) : null}
            down={canMove(rows, index, 1) ? () => setRows(move(rows, index, 1)) : null}
            onChange={(next) => change(index, next)}
            onRepair={(instruction) => void repair(row, instruction)}
          />
        ))}
      </ol>
      <MusicFields
        there={music.there}
        level={level}
        duck={duck}
        locked={locked}
        onLevel={setLevel}
        onDuck={setDuck}
      />
      <Length rows={rows} before={timeline.items} warnings={touched ? [] : timeline.warnings} />
      <CutProblem error={error} />
      <div className="inline-actions">
        <button type="button" className="primary-button" disabled={locked || !touched} onClick={() => void cut(rows)}>
          {cutting ? "Cutting the film..." : "Cut the film again (free)"}
        </button>
        <button
          type="button"
          className="secondary-button"
          aria-expanded={previewing}
          disabled={cutting}
          onClick={() => setPreviewing(!previewing)}
        >
          {previewing ? "Close the preview" : "Preview the shots"}
        </button>
        {touched && (
          <button type="button" className="secondary-button" disabled={locked} onClick={() => show(timeline)}>
            Undo my changes
          </button>
        )}
        {timeline.changed && !touched && (
          <button type="button" className="secondary-button" disabled={locked} onClick={() => void cut([])}>
            Back to the studio&apos;s own cut
          </button>
        )}
        <ExportForEditors productionId={productionId} title={title} />
      </div>
      {previewing && <TimelinePreview productionId={productionId} rows={rows} />}
    </Panel>
  );
}

/** How long the film lasts, and which lines of the cut as it is have too little room. */
function Length({
  rows,
  before,
  warnings,
}: {
  rows: StudioTimelineRow[];
  before: StudioTimelineRow[];
  warnings: string[];
}) {
  const [now, old] = [filmLength(rows), filmLength(before)];
  return (
    <>
      <p aria-live="polite">
        The film lasts <strong>{now} seconds</strong>
        {now === old ? "." : `, ${old} before your changes.`}
      </p>
      {warnings.length > 0 && (
        <SystemMessage tone="warning" title="Some lines need more room">
          {warnings.join(" ")}
        </SystemMessage>
      )}
    </>
  );
}

function CutProblem({ error }: { error: string | null }) {
  return error ? (
    <SystemMessage tone="critical" title="That did not work">
      {error}
    </SystemMessage>
  ) : null;
}

function Row({
  row,
  number,
  locked,
  up,
  down,
  onChange,
  onRepair,
}: {
  row: StudioTimelineRow;
  number: number;
  locked: boolean;
  up: (() => void) | null;
  down: (() => void) | null;
  onChange: (row: StudioTimelineRow) => void;
  onRepair: (instruction: string) => void;
}) {
  const id = useId();
  return (
    <li className="info-card">
      <p>
        <strong>Shot {number}</strong> <span className="muted">{row.part}</span>
      </p>
      <p>{row.description}</p>
      <div className="field-row">
        {row.takes.length > 1 && (
          <div className="field">
            <label htmlFor={`${id}-take`}>Take</label>
            <select
              id={`${id}-take`}
              value={row.asset_id}
              disabled={locked}
              onChange={(event) => onChange(trim(row, { asset_id: event.target.value }))}
            >
              {row.takes.map((take, index) => (
                <option key={take.asset_id} value={take.asset_id}>
                  Take {index + 1}
                </option>
              ))}
            </select>
          </div>
        )}
        {!row.still && (
          <Seconds
            id={`${id}-start`}
            label="Starts at (s)"
            value={row.in_s}
            max={row.length_s}
            locked={locked}
            onChange={(in_s) => onChange(trim(row, { in_s }))}
          />
        )}
        <Seconds
          id={`${id}-length`}
          label={row.still ? "Length (s)" : `Length (s), ${row.length_s} filmed`}
          value={row.duration_s}
          max={row.length_s}
          locked={locked}
          onChange={(duration_s) => onChange(trim(row, { duration_s }))}
        />
        {number > 1 && (
          <div className="field">
            <label htmlFor={`${id}-enter`}>Comes in with</label>
            <select
              id={`${id}-enter`}
              value={row.enter}
              disabled={locked}
              onChange={(event) => onChange({ ...row, enter: event.target.value })}
            >
              {Object.entries(TRANSITIONS).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        )}
        <button
          type="button"
          className="secondary-button"
          aria-label={`Move shot ${number} earlier`}
          disabled={locked || !up}
          onClick={() => up?.()}
        >
          Earlier
        </button>
        <button
          type="button"
          className="secondary-button"
          aria-label={`Move shot ${number} later`}
          disabled={locked || !down}
          onClick={() => down?.()}
        >
          Later
        </button>
      </div>
      {row.repair_usd !== null && <RepairForm number={number} price={row.repair_usd} locked={locked} onRepair={onRepair} />}
    </li>
  );
}

/** A number that is taken over when the person leaves the field, so that they can type freely. */
function Seconds({
  id,
  label,
  value,
  max,
  locked,
  onChange,
}: {
  id: string;
  label: string;
  value: number;
  max: number;
  locked: boolean;
  onChange: (seconds: number) => void;
}) {
  const [typed, setTyped] = useState<string | null>(null);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        min={0}
        max={max}
        step="0.1"
        value={typed ?? value}
        disabled={locked}
        onChange={(event) => setTyped(event.target.value)}
        onBlur={() => {
          const seconds = Number(typed);
          if (typed !== null && typed.trim() !== "" && Number.isFinite(seconds)) onChange(seconds);
          setTyped(null);
        }}
      />
    </div>
  );
}

function MusicFields({
  there,
  level,
  duck,
  locked,
  onLevel,
  onDuck,
}: {
  /** Whether the film has music at all. */
  there: boolean;
  level: number;
  duck: boolean;
  locked: boolean;
  onLevel: (db: number) => void;
  onDuck: (on: boolean) => void;
}) {
  if (!there) return null;
  return (
    <div className="field-row">
      <div className="field">
        <label htmlFor="music-level">Music: {level === 0 ? "as the studio set it" : `${Math.abs(level)} dB ${level > 0 ? "louder" : "quieter"}`}</label>
        <input
          id="music-level"
          type="range"
          min={-12}
          max={12}
          step={1}
          value={level}
          disabled={locked}
          onChange={(event) => onLevel(Number(event.target.value))}
        />
      </div>
      <label>
        <input type="checkbox" checked={duck} disabled={locked} onChange={(event) => onDuck(event.target.checked)} /> Quieter
        while somebody speaks
      </label>
    </div>
  );
}
