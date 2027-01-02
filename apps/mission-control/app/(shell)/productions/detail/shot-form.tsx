"use client";

import { useState } from "react";

import { SystemMessage } from "../../../components/status";
import { editStudioShot, errorWords, type StudioShot, type StudioShotEdit } from "../../../lib/api-client";
import { CameraPicker } from "./camera-picker";
import { MAX_PANELS } from "./comic";

const TEXTS = [
  { key: "description", label: "What we see", max: 3000, rows: 4 },
  { key: "camera", label: "Camera", max: 300, rows: 1 },
  { key: "dialogue", label: "What the character says", max: 1000, rows: 2 },
  { key: "narration", label: "What the narrator says", max: 1000, rows: 2 },
] as const;

const NOTES = [
  { key: "voice_notes", label: "How the voices sound" },
  { key: "sound_notes", label: "Sound effects" },
  { key: "music_notes", label: "Music" },
  { key: "setting_notes", label: "Background and ground" },
  { key: "clip_notes", label: "Other notes for this clip" },
] as const;

type Act = (label: string, work: () => Promise<unknown>) => void;
type Texts = Record<(typeof TEXTS | typeof NOTES)[number]["key"], string>;

function textsOf(shot: StudioShot): Texts {
  const texts = TEXTS.map(({ key }) => [key, shot[key] ?? ""]);
  const notes = NOTES.map(({ key }) => [key, shot.metadata[key] ?? ""]);
  return Object.fromEntries([...texts, ...notes]) as Texts;
}

/** What the form changes on the shot. Only that is sent. */
function changesIn(shot: StudioShot, now: { texts: Texts; panels: string[]; matters: boolean; seconds: string }) {
  const before = textsOf(shot);
  const edit: StudioShotEdit = {};
  for (const { key } of [...TEXTS, ...NOTES]) {
    if (now.texts[key].trim() !== before[key]) edit[key] = now.texts[key].trim();
  }
  const panels = now.panels.map((text) => text.trim()).filter(Boolean);
  if (panels.join("\n") !== (shot.metadata.panels ?? []).join("\n")) edit.panels = panels;
  if (now.matters !== (shot.metadata.setting_matters ?? false)) edit.setting_matters = now.matters;
  if (Number(now.seconds) !== shot.duration_s) edit.duration_s = Number(now.seconds);
  return edit;
}

/** Everything about one shot that a person can write. The clip is filmed from these words. */
export function ShotForm({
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
  const [texts, setTexts] = useState(() => textsOf(shot));
  const [panels, setPanels] = useState(shot.metadata.panels ?? []);
  const [matters, setMatters] = useState(shot.metadata.setting_matters ?? false);
  const [seconds, setSeconds] = useState(String(shot.duration_s ?? ""));
  const [problem, setProblem] = useState<string | null>(null);
  const edit = changesIn(shot, { texts, panels, matters, seconds });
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
      {panels.length > 0 && <PanelFields panels={panels} onChange={setPanels} />}
      {NOTES.map(({ key, label }) => (
        <div className="field" key={key}>
          <label htmlFor={`${key}-${shot.id}`}>{label}</label>
          <textarea
            id={`${key}-${shot.id}`}
            rows={2}
            maxLength={300}
            value={texts[key]}
            onChange={(event) => setTexts({ ...texts, [key]: event.target.value })}
          />
          {key === "setting_notes" && (
            <label>
              <input type="checkbox" checked={matters} onChange={(event) => setMatters(event.target.checked)} /> It matters
              in this shot, so check it strictly
            </label>
          )}
        </div>
      ))}
      <div className="field">
        <label htmlFor={`seconds-${shot.id}`}>Length in seconds (10 to 15)</label>
        <input
          id={`seconds-${shot.id}`}
          type="number"
          min={Math.min(10, shot.duration_s ?? 10)}
          max={15}
          step="0.5"
          value={seconds}
          onChange={(event) => setSeconds(event.target.value)}
        />
        <p className="muted">
          Shorter clips cost nearly as much and don&apos;t cut together well. You can trim the finished clip for free.
        </p>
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

function PanelFields({ panels, onChange }: { panels: string[]; onChange: (panels: string[]) => void }) {
  return (
    <fieldset className="panel-fields">
      <legend>Comic panels</legend>
      <ol>
        {panels.map((text, index) => (
          <li key={index}>
            <textarea
              aria-label={`Panel ${index + 1}`}
              rows={2}
              maxLength={300}
              value={text}
              onChange={(event) => onChange(panels.map((old, at) => (at === index ? event.target.value : old)))}
            />
          </li>
        ))}
      </ol>
      <button
        type="button"
        className="secondary-button"
        disabled={panels.length >= MAX_PANELS}
        onClick={() => onChange([...panels, ""])}
      >
        Add a panel
      </button>
      <p className="muted">
        Empty a panel to take it out. Empty them all, or change what we see, and the Storyboard Artist plans them anew.
      </p>
    </fieldset>
  );
}
