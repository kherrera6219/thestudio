"use client";

import { useId, useState } from "react";

import { SystemMessage } from "../../../components/status";
import {
  addStudioPicture,
  errorWords,
  type StudioPictureKind,
  type StudioProductionDetail,
} from "../../../lib/api-client";
import { pictureForUpload } from "../../../lib/picture-file";

const KINDS: { kind: StudioPictureKind; label: string; name: string; hint: string }[] = [
  { kind: "character", label: "A character", name: "Name of the character", hint: "Every shot with this character follows the picture." },
  { kind: "location", label: "A place", name: "Name of the place", hint: "Every shot in this place follows the picture." },
  {
    kind: "product",
    label: "A product or thing",
    name: "Name of the product",
    hint: "It is followed in every shot whose description names it, word for word.",
  },
  { kind: "style", label: "A look", name: "", hint: "Only its colors, light and style are followed, not what it shows." },
];

/** The names this film has for a kind, so that the picture lands on the right one. */
function namesOf(production: StudioProductionDetail, kind: StudioPictureKind): string[] {
  const brief = production.brief as { characters?: { name: string }[]; locations?: string[] };
  if (kind === "character") return (brief.characters ?? []).map((one) => one.name);
  return kind === "location" ? (brief.locations ?? []) : [];
}

export function OwnPictureForm({
  production,
  busy,
  act,
}: {
  production: StudioProductionDetail;
  busy: string | null;
  act: (label: string, work: () => Promise<unknown>) => void;
}) {
  const id = useId();
  const [kind, setKind] = useState<StudioPictureKind>("character");
  const [name, setName] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [mine, setMine] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [added, setAdded] = useState(false);
  const chosen = KINDS.find((one) => one.kind === kind) ?? KINDS[0];
  const ready = file !== null && mine && (kind === "style" || name.trim() !== "");

  // A refusal is about this picture, so it stands beside it.
  const send = () =>
    act("picture", async () => {
      setProblem(null);
      setAdded(false);
      try {
        const picture_base64 = await pictureForUpload(file as File);
        await addStudioPicture(production.production_id, {
          kind,
          name: name.trim(),
          picture_base64,
          rights_confirmed: mine,
        });
        setAdded(true);
        setMine(false);
      } catch (error) {
        setProblem(errorWords(error, "The picture was not added."));
      }
    });
  return (
    <form
      className="shot-form"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      <div className="field">
        <label htmlFor={`${id}-kind`}>What it shows</label>
        <select id={`${id}-kind`} value={kind} onChange={(event) => setKind(event.target.value as StudioPictureKind)}>
          {KINDS.map((one) => (
            <option key={one.kind} value={one.kind}>
              {one.label}
            </option>
          ))}
        </select>
        <p className="muted">{chosen.hint}</p>
      </div>
      {chosen.name && (
        <div className="field">
          <label htmlFor={`${id}-name`}>{chosen.name}</label>
          <input
            id={`${id}-name`}
            list={`${id}-names`}
            maxLength={120}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <datalist id={`${id}-names`}>
            {namesOf(production, kind).map((one) => (
              <option key={one} value={one} />
            ))}
          </datalist>
        </div>
      )}
      <div className="field">
        <label htmlFor={`${id}-file`}>Picture (PNG, JPEG or WebP)</label>
        <input
          id={`${id}-file`}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
        />
      </div>
      <label>
        <input type="checkbox" checked={mine} onChange={(event) => setMine(event.target.checked)} /> I may use this
        picture, and it shows no real person, no known character and no one else&apos;s brand.
      </label>
      {problem && (
        <SystemMessage tone="critical" title="The picture was not added">
          {problem}
        </SystemMessage>
      )}
      <p role="status">{added ? "The film follows this picture now." : ""}</p>
      <div className="inline-actions">
        <button type="submit" className="primary-button" disabled={busy !== null || !ready}>
          {busy === "picture" ? "Checking the picture..." : "Add the picture"}
        </button>
      </div>
      <p className="muted">
        The rights check looks at it first, which sends it to the model that does that work. Pictures of shots go to the
        video model too.
      </p>
    </form>
  );
}
