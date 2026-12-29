"use client";

import { useState } from "react";

import { Panel } from "../../../components/panel";
import {
  drawStudioStoryboard,
  studioAssetUrl,
  type StudioFrame,
  type StudioProductionDetail,
  type StudioShot,
} from "../../../lib/api-client";
import { usd } from "../../../lib/studio";
import { ComicPages, comicDrawn, usualPages } from "./comic";
import { ShotForm } from "./shot-form";

type Act = (label: string, work: () => Promise<unknown>) => void;

/** What one picture costs, from the film's own estimate. */
function pricePerPicture(production: StudioProductionDetail, shots: StudioShot[]): number {
  const pages = shots.reduce((sum, shot) => sum + usualPages(shot), 0);
  return (production.metadata.script?.estimate?.lines?.storyboard ?? 0) / Math.max(1, pages);
}

/** The pages that a comic of these shots takes: what is planned, else what is usual. */
function pagesOf(shots: StudioShot[]): number {
  return shots.reduce((sum, shot) => {
    const panels = shot.metadata.panels?.length ?? 0;
    return sum + (panels ? Math.ceil(panels / 4) : usualPages(shot));
  }, 0);
}

/** The film as a comic, scene by scene. Until the filming starts each shot can be changed and drawn again. */
export function Storyboard({
  production,
  busy,
  act,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  act: Act;
}) {
  const { production_id: productionId, status, scenes } = production;
  const [editing, setEditing] = useState<string | null>(null);
  const shots = scenes.flatMap((scene) => scene.shots);
  const frames = new Map((production.metadata.script?.storyboard ?? []).map((frame) => [frame.shot_id, frame]));
  const shown = shots.some((shot) => frames.get(shot.id)?.asset_id || shot.metadata.panels?.length);
  const open = status === "brief_locked";
  if (shots.length === 0 || (!open && !shown)) return null;

  const each = pricePerPicture(production, shots);
  const noComic = shots.filter((shot) => !comicDrawn(shot, frames.get(shot.id)));
  const draw = (options: { shotIds?: string[]; comic?: boolean }) =>
    act("storyboard", () => drawStudioStoryboard(productionId, options));
  return (
    <Panel
      title="Storyboard"
      description={
        open
          ? "The film as a comic, before anything is filmed. The clips are filmed from these panels and notes, so change here what should be different."
          : "The comic the film was planned with."
      }
      actions={
        open &&
        noComic.length > 0 && (
          <button type="button" className="primary-button" disabled={busy !== null} onClick={() => draw({ comic: true })}>
            {busy === "storyboard" ? "Drawing..." : `Draw the comic (about ${usd(each * pagesOf(noComic))})`}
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
      {scenes.map((scene, index) => (
        <section key={scene.id} className="storyboard-scene">
          <h3>
            Scene {index + 1}: {scene.title}
          </h3>
          <ol className="storyboard" aria-label={`Storyboard of scene ${index + 1}`}>
            {scene.shots.map((shot) => {
              const number = shots.indexOf(shot) + 1;
              const frame = frames.get(shot.id);
              const comic = Boolean(shot.metadata.panels?.length);
              const redraw = comic || !frame?.asset_id;
              const price = usd(each * (redraw ? pagesOf([shot]) : 1));
              const redrawWords = `${comic || frame?.asset_id ? "Redraw" : "Draw"} (${price})`;
              return (
                <li key={shot.id} className="info-card">
                  <Shot productionId={productionId} shot={shot} frame={frame} number={number} />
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
                        aria-label={`Edit panels and notes of shot ${number}`}
                        disabled={busy !== null}
                        onClick={() => setEditing(shot.id)}
                      >
                        Edit panels and notes
                      </button>
                      <button
                        type="button"
                        className="secondary-button"
                        aria-label={`${redrawWords}, shot ${number}`}
                        disabled={busy !== null}
                        onClick={() => draw({ shotIds: [shot.id], comic: redraw })}
                      >
                        {redrawWords}
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </section>
      ))}
    </Panel>
  );
}

/** The comic of a shot; until there is one, its single picture. */
function Shot(props: { productionId: string; shot: StudioShot; frame: StudioFrame | undefined; number: number }) {
  const { shot, frame, number } = props;
  if (!shot.metadata.panels?.length && !frame?.comic) return <Frame {...props} />;
  const title = `Shot ${number}`;
  return (
    <div>
      <h4>
        {title}
        {shot.duration_s ? <span className="muted">, {shot.duration_s} s</span> : null}
      </h4>
      <ComicPages {...props} title={title} />
      {frame?.comic?.error ? <p>{errorOf(frame.comic.error)}</p> : null}
    </div>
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

const NOTES = [
  ["voice_notes", "Voices"],
  ["sound_notes", "Sound effects"],
  ["music_notes", "Music"],
  ["setting_notes", "Background and ground"],
  ["clip_notes", "Your notes"],
] as const;

function ShotWords({ shot }: { shot: StudioShot }) {
  const { metadata } = shot;
  const notes = NOTES.filter(([key]) => metadata[key]);
  return (
    <div className="shot-words">
      {shot.dialogue && <p className="speech">&ldquo;{shot.dialogue}&rdquo;</p>}
      {shot.narration && <p className="speech">Narrator: &ldquo;{shot.narration}&rdquo;</p>}
      <p>{shot.description}</p>
      {shot.camera && <p className="muted">Camera: {shot.camera}</p>}
      {notes.length > 0 && (
        <dl>
          {notes.map(([key, label]) => (
            <div key={key}>
              <dt>{label}</dt>
              <dd>
                {metadata[key]}
                {key === "setting_notes" && metadata.setting_matters && <strong> (matters here)</strong>}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
