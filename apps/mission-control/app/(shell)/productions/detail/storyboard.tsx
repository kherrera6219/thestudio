"use client";

import { useState } from "react";

import { Panel } from "../../../components/panel";
import { SystemMessage } from "../../../components/status";
import {
  drawStudioStoryboard,
  editStudioShot,
  errorWords,
  studioAssetUrl,
  type StudioFrame,
  type StudioProductionDetail,
  type StudioShot,
  type StudioShotEdit,
} from "../../../lib/api-client";
import { usd } from "../../../lib/studio";
import { CameraPicker } from "./camera-picker";

type Act = (label: string, work: () => Promise<unknown>) => void;

/** What one picture costs, from the film's own estimate. */
function pricePerPicture(production: StudioProductionDetail, shots: number): number {
  return (production.metadata.script?.estimate?.lines?.storyboard ?? 0) / Math.max(1, shots);
}

/** Every shot as a picture in order. Until the filming starts each can be changed and drawn again. */
export function Storyboard({
  production,
  busy,
  act,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  act: Act;
}) {
  const { production_id: productionId, status } = production;
  const [editing, setEditing] = useState<string | null>(null);
  const shots = production.scenes.flatMap((scene) => scene.shots);
  const frames = new Map((production.metadata.script?.storyboard ?? []).map((frame) => [frame.shot_id, frame]));
  const drawn = shots.filter((shot) => frames.get(shot.id)?.asset_id).length;
  const open = status === "brief_locked";
  if (shots.length === 0 || (!open && drawn === 0)) return null;

  const each = pricePerPicture(production, shots.length);
  const missing = shots.length - drawn;
  const draw = (shotIds: string[] = []) => act("storyboard", () => drawStudioStoryboard(productionId, shotIds));
  return (
    <Panel
      title="Storyboard"
      description={
        open
          ? "The film as pictures, before anything is filmed. Change a shot here and the price follows."
          : "The pictures the film was planned with."
      }
      actions={
        open &&
        missing > 0 && (
          <button type="button" className="secondary-button" disabled={busy !== null} onClick={() => draw()}>
            {busy === "storyboard" ? "Drawing..." : `Draw ${missing} ${missing === 1 ? "picture" : "pictures"} (about ${usd(each * missing)})`}
          </button>
        )
      }
    >
      {open && (
        <p aria-live="polite">
          Making this film costs about <strong>{usd(production.cost_estimate_usd)}</strong>, with your cap at{" "}
          {usd(production.cost_cap_usd)}.
        </p>
      )}
      <ol className="storyboard" aria-label="Storyboard">
        {shots.map((shot, index) => (
          <li key={shot.id} className="info-card">
            <Frame productionId={productionId} shot={shot} frame={frames.get(shot.id)} number={index + 1} />
            {editing === shot.id ? (
              <ShotForm
                productionId={productionId}
                shot={shot}
                act={act}
                busy={busy}
                onClose={() => setEditing(null)}
              />
            ) : (
              <ShotWords shot={shot} />
            )}
            {open && editing !== shot.id && (
              <div className="inline-actions">
                <button
                  type="button"
                  className="secondary-button"
                  aria-label={`Edit shot ${index + 1}`}
                  disabled={busy !== null}
                  onClick={() => setEditing(shot.id)}
                >
                  Edit
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  aria-label={`${frames.get(shot.id)?.asset_id ? "Redraw" : "Draw"} shot ${index + 1}`}
                  disabled={busy !== null}
                  onClick={() => draw([shot.id])}
                >
                  {frames.get(shot.id)?.asset_id ? "Redraw" : "Draw"} ({usd(each)})
                </button>
              </div>
            )}
          </li>
        ))}
      </ol>
    </Panel>
  );
}

function Frame({
  productionId,
  shot,
  frame,
  number,
}: {
  productionId: string;
  shot: StudioShot;
  frame: StudioFrame | undefined;
  number: number;
}) {
  const title = `Shot ${number}`;
  return (
    <figure>
      {frame?.asset_id ? (
        // eslint-disable-next-line @next/next/no-img-element -- served by the gateway, not a static file
        <img src={studioAssetUrl(productionId, frame.asset_id)} alt={`${title}: ${shot.description}`} loading="lazy" />
      ) : (
        <div className="storyboard-empty">{frame?.status === "failed" ? "Could not be drawn" : "Not drawn yet"}</div>
      )}
      <figcaption>
        <strong>{title}</strong>
        {shot.duration_s ? <span className="muted">, {shot.duration_s} s</span> : null}
      </figcaption>
      {frame?.error ? <p className="muted">{errorOf(frame.error)}</p> : null}
    </figure>
  );
}

/** The gateway keeps why a picture failed as a text, or as a refusal with its findings. */
function errorOf(error: unknown): string {
  if (typeof error === "string") return error;
  const status = (error as { status?: string }).status;
  return status === "rights_blocked"
    ? "The rights check stopped this picture. Change what we see."
    : "The picture service refused this shot. Change what we see.";
}

function ShotWords({ shot }: { shot: StudioShot }) {
  return (
    <div>
      <p>{shot.description}</p>
      {shot.camera && <p className="muted">Camera: {shot.camera}</p>}
      {shot.dialogue && <p>&ldquo;{shot.dialogue}&rdquo;</p>}
      {shot.narration && <p>Narrator: &ldquo;{shot.narration}&rdquo;</p>}
    </div>
  );
}

const TEXTS = [
  { key: "description", label: "What we see", max: 3000, rows: 4 },
  { key: "camera", label: "Camera", max: 300, rows: 1 },
  { key: "dialogue", label: "What the character says", max: 1000, rows: 2 },
  { key: "narration", label: "What the narrator says", max: 1000, rows: 2 },
] as const;

function ShotForm({
  productionId,
  shot,
  act,
  busy,
  onClose,
}: {
  productionId: string;
  shot: StudioShot;
  act: Act;
  busy: string | null;
  onClose: () => void;
}) {
  const [texts, setTexts] = useState({
    description: shot.description,
    camera: shot.camera ?? "",
    dialogue: shot.dialogue ?? "",
    narration: shot.narration ?? "",
  });
  const [seconds, setSeconds] = useState(String(shot.duration_s ?? ""));
  const [problem, setProblem] = useState<string | null>(null);
  const edit: StudioShotEdit = {};
  for (const { key } of TEXTS) {
    if (texts[key].trim() !== (shot[key] ?? "")) edit[key] = texts[key].trim();
  }
  if (Number(seconds) !== shot.duration_s) edit.duration_s = Number(seconds);
  const changed = Object.keys(edit).length > 0 && Number(seconds) > 0;

  // A refusal is about these words, so it stands beside them and the words stay.
  const save = () =>
    act("shot", async () => {
      setProblem(null);
      try {
        await editStudioShot(productionId, shot.id, edit);
        onClose();
      } catch (error) {
        setProblem(errorWords(error, "The change was not saved."));
      }
    });
  return (
    <form
      className="shot-form"
      onSubmit={(event) => {
        event.preventDefault();
        save();
      }}
    >
      {TEXTS.map(({ key, label, max, rows }) => (
        <div className="field" key={key}>
          <label htmlFor={`${key}-${shot.id}`}>{label}</label>
          <textarea
            id={`${key}-${shot.id}`}
            rows={rows}
            maxLength={max}
            value={texts[key]}
            onChange={(event) => setTexts({ ...texts, [key]: event.target.value })}
          />
          {key === "camera" && <CameraPicker onPick={(camera) => setTexts({ ...texts, camera })} />}
        </div>
      ))}
      <div className="field">
        <label htmlFor={`seconds-${shot.id}`}>Length in seconds (2 to 15)</label>
        <input
          id={`seconds-${shot.id}`}
          type="number"
          min={2}
          max={15}
          step="0.5"
          value={seconds}
          onChange={(event) => setSeconds(event.target.value)}
        />
        {Number(seconds) > 10 && (
          <p className="muted">A clip over 10 seconds can&apos;t be repaired later, only filmed again.</p>
        )}
      </div>
      {problem && (
        <SystemMessage tone="critical" title="The change was not saved">
          {problem}
        </SystemMessage>
      )}
      <div className="inline-actions">
        <button type="submit" className="primary-button" disabled={busy !== null || !changed}>
          {busy === "shot" ? "Checking..." : "Save change"}
        </button>
        <button type="button" className="secondary-button" disabled={busy !== null} onClick={onClose}>
          Cancel
        </button>
      </div>
      <p className="muted">The rights check reads the new words, then the film is priced again.</p>
    </form>
  );
}
