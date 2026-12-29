"use client";

import { useState } from "react";

import {
  chooseStudioClip,
  errorWords,
  setStudioFilmNote,
  type StudioClipChoice,
  type StudioFixPlan,
  type StudioPlannedShot,
} from "../../../lib/api-client";

/** One thing at a time: what is being saved, and what went wrong with it. */
function useSaving(onChange: () => unknown) {
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  async function save(work: () => Promise<unknown>): Promise<boolean> {
    setSaving(true);
    setProblem(null);
    try {
      await work();
      await onChange();
      return true;
    } catch (error) {
      setProblem(errorWords(error, "That could not be saved. Try again."));
      return false;
    } finally {
      setSaving(false);
    }
  }
  return { saving, problem, save };
}

function Problem({ children }: { children: string | null }) {
  return children ? (
    <p role="alert" className="video-actions-error">
      {children}
    </p>
  ) : null;
}

/** The client's word on one shot: a note, and what happens with its clip. */
export function ClipChoice({
  productionId,
  shot,
  disabled,
  onChange,
}: {
  productionId: string;
  shot: StudioPlannedShot;
  disabled: boolean;
  onChange: () => unknown;
}) {
  const [note, setNote] = useState(shot.note);
  const { saving, problem, save } = useSaving(onChange);
  const off = disabled || saving;
  const field = `note-${shot.shot_id}`;
  const choose = (choice: StudioClipChoice) =>
    void save(() => chooseStudioClip(productionId, shot.shot_id, choice, note.trim()));
  const cannotChange = !note.trim() && !shot.fix;
  return (
    <div className="clip-choice" role="group" aria-label={`Your choice for shot ${shot.shot_id}`}>
      <div className="field">
        <label htmlFor={field}>Your notes for shot {shot.shot_id}</label>
        <textarea
          id={field}
          rows={2}
          maxLength={1000}
          placeholder="For example: keep the ant's armor black"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </div>
      <div className="inline-actions">
        {shot.has_clip && (
          <>
            <button type="button" className="secondary-button" disabled={off} onClick={() => choose("accept")}>
              Keep this clip
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={off || cannotChange}
              title={cannotChange ? "Write what should be different first" : undefined}
              onClick={() => choose("change")}
            >
              Change this clip
            </button>
          </>
        )}
        <button type="button" className="secondary-button" disabled={off} onClick={() => choose("refilm")}>
          {shot.has_clip ? "Film it new" : "Save the notes"}
        </button>
        <button type="button" className="secondary-button" disabled={off} onClick={() => choose("leave_out")}>
          Leave it out
        </button>
      </div>
      <Problem>{problem}</Problem>
    </div>
  );
}

/** Shots the client took out, each with a way back. */
export function LeftOut({
  productionId,
  shots,
  disabled,
  onChange,
}: {
  productionId: string;
  shots: StudioFixPlan["left_out"];
  disabled: boolean;
  onChange: () => unknown;
}) {
  const { saving, problem, save } = useSaving(onChange);
  if (shots.length === 0) return null;
  return (
    <div>
      <p>Left out of the film:</p>
      <ul aria-label="Shots left out">
        {shots.map((shot) => (
          <li key={shot.shot_id}>
            Shot {shot.shot_id}: {shot.description}{" "}
            <button
              type="button"
              className="secondary-button"
              disabled={disabled || saving}
              aria-label={`Put shot ${shot.shot_id} back`}
              onClick={() => void save(() => chooseStudioClip(productionId, shot.shot_id, "put_back", ""))}
            >
              Put it back
            </button>
          </li>
        ))}
      </ul>
      <Problem>{problem}</Problem>
    </div>
  );
}

/** A note for the whole film, there whenever the studio waits. */
export function FilmNote({
  productionId,
  saved,
  disabled,
  onChange,
}: {
  productionId: string;
  saved: string;
  disabled: boolean;
  onChange: () => unknown;
}) {
  const [text, setText] = useState(saved);
  const { saving, problem, save } = useSaving(onChange);
  const note = text.trim();
  return (
    <div className="field film-note">
      <label htmlFor="film-note">Your notes for the whole film</label>
      <textarea
        id="film-note"
        rows={2}
        maxLength={1000}
        placeholder="For example: more rain, and keep the camera low"
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <p className="muted">
        Everyone who films or checks a clip from now on follows them. Clips that are good already stay as they are.
      </p>
      <div className="inline-actions">
        <button
          type="button"
          className="secondary-button"
          disabled={disabled || saving || note === saved}
          onClick={() => void save(() => setStudioFilmNote(productionId, note))}
        >
          {saving ? "Saving..." : "Save notes"}
        </button>
        {saved && note === saved && <span role="status">Saved</span>}
        {note !== saved && <strong role="status">Not saved yet. Save your notes before you film.</strong>}
      </div>
      <Problem>{problem}</Problem>
    </div>
  );
}
