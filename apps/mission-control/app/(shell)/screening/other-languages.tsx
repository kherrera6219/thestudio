"use client";

import { useEffect, useId, useRef, useState } from "react";

import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import {
  errorWords,
  getStudioProduction,
  makeStudioLanguage,
  studioAssetUrl,
  untilIdle,
  type StudioLanguage,
} from "../../lib/api-client";
import { LANGUAGES } from "../../lib/languages";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";
import { safeFileName } from "../../lib/video-files";

type Film = Awaited<ReturnType<typeof getStudioProduction>>;

const FINISHED = "delivered";

/** Subtitles of a finished cut in other languages, and its narrator dubbed. */
export function OtherLanguages({
  productionId,
  title,
  onMade,
}: {
  productionId: string;
  title: string;
  /** There may be a dubbed version to watch. */
  onMade: () => Promise<void>;
}) {
  const id = useId();
  const [film, setFilm] = useState<Film | null>(null);
  const [language, setLanguage] = useState("es");
  const [dub, setDub] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    getStudioProduction(productionId)
      .then((loaded) => {
        if (alive.current) setFilm(loaded);
      })
      .catch(() => undefined);
    return () => {
      alive.current = false;
    };
  }, [productionId]);

  if (!film) return null;
  const shots = film.scenes.flatMap((scene) => scene.shots);
  const narrated = shots.some((shot) => shot.narration);
  if (!narrated && !shots.some((shot) => shot.dialogue)) return null;
  const canDub = narrated && film.status !== FINISHED;

  async function make() {
    setBusy(true);
    setError(null);
    try {
      await makeStudioLanguage(productionId, language, dub && canDub);
      const done = await untilIdle(productionId, () => alive.current);
      if (!done) return;
      setFilm(done);
      if (done.step_problem?.kind === "language") throw new Error(done.step_problem.error);
      await onMade();
    } catch (cause) {
      setError(operatorRecoveryMessage(errorWords(cause, "The other language could not be made.")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel title="Other languages">
      <p className="muted">
        Subtitles come as a file you can add when you upload the film.{" "}
        {narrated
          ? "A dubbed version has the narrator speak the language. What characters say inside the clips stays as it was filmed."
          : "This film has no narrator, so it cannot be dubbed: its characters speak inside the clips."}
      </p>
      <form
        className="shot-form"
        onSubmit={(event) => {
          event.preventDefault();
          void make();
        }}
      >
        <div className="field">
          <label htmlFor={id}>Language</label>
          <select id={id} value={language} disabled={busy} onChange={(event) => setLanguage(event.target.value)}>
            {LANGUAGES.map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        </div>
        {canDub && (
          <label>
            <input type="checkbox" checked={dub} disabled={busy} onChange={(event) => setDub(event.target.checked)} />{" "}
            Dub the narrator too
          </label>
        )}
        <div className="inline-actions">
          <button type="submit" className="secondary-button" disabled={busy}>
            {busy ? "Working on it..." : dub && canDub ? "Make subtitles and dub (usually a few cents)" : "Make subtitles (usually a few cents)"}
          </button>
        </div>
      </form>
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
        </SystemMessage>
      )}
      <Made languages={Object.values(film.metadata.languages ?? {})} film={film} productionId={productionId} title={title} />
    </Panel>
  );
}

function Made({
  languages,
  film,
  productionId,
  title,
}: {
  languages: StudioLanguage[];
  film: Film;
  productionId: string;
  title: string;
}) {
  if (languages.length === 0) return null;
  const cutAt = film.metadata.render?.rendered_at ?? "";
  return (
    <ul aria-label="Languages of this film">
      {languages.map((made) => (
        <li key={made.language}>
          <a
            href={studioAssetUrl(productionId, made.subtitles_asset_id)}
            download={`${safeFileName(`${title} ${made.name}`)}.srt`}
          >
            {made.name} subtitles
          </a>
          {made.masters.length > 0 && <span className="muted"> and a dubbed version, among the cuts above</span>}
          {made.problems.length > 0 && (
            <p role="alert">Some lines could not be spoken, so there is no dubbed version. Try it again.</p>
          )}
          {made.masters.some((master) => !master.passed) && (
            <p role="alert">The dubbed version did not pass the technical check.</p>
          )}
          {made.long_lines.length > 0 && (
            <p className="muted">
              {made.long_lines.length} {made.long_lines.length === 1 ? "line runs" : "lines run"} on into the next shot.
              Watch those before you publish.
            </p>
          )}
          {cutAt > made.at && <p role="alert">The film was cut again since. Make this language again.</p>}
        </li>
      ))}
    </ul>
  );
}
