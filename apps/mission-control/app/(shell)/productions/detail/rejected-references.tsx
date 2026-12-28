"use client";

import { useState } from "react";

import { studioAssetUrl, type StudioArtDecision } from "../../../lib/api-client";
import { plainName } from "../../../lib/producer";

export type Produce = (redoReferences?: string[], filmWithout?: string[], usePictures?: string[]) => void;

/** "character:mara" is a reference picture of the character Mara. */
export const referenceName = (reference: string): string => plainName(reference.replace(":", ": "));

/** One version of a picture with what the Art Reviewer said about it. */
function Version({
  productionId,
  name,
  label,
  picture,
  picked,
  onPick,
}: {
  productionId: string;
  name: string;
  label: string;
  picture: { asset_id: string; issues: string[] };
  picked: boolean;
  onPick: () => void;
}) {
  const url = studioAssetUrl(productionId, picture.asset_id);
  return (
    <div className="picture-version">
      <a href={url} target="_blank" rel="noreferrer">
        {/* eslint-disable-next-line @next/next/no-img-element -- served by the gateway, not a static file */}
        <img src={url} alt={`${name}, ${label.toLowerCase()}`} />
      </a>
      <label>
        <input type="radio" name={`version of ${name}`} checked={picked} onChange={onPick} /> {label}
      </label>
      <ul>
        {picture.issues.map((issue) => (
          <li key={issue}>{issue}</li>
        ))}
      </ul>
    </div>
  );
}

/** Pictures that the Art Reviewer turned down twice. The person has the last word, on either version. */
export function RejectedReferences({
  productionId,
  waitingArt,
  busy,
  onProduce,
}: {
  productionId: string;
  waitingArt: StudioArtDecision[];
  busy: string | null;
  onProduce: Produce;
}) {
  // By reference: the earlier version that was picked over the newest.
  const [earlier, setEarlier] = useState<Record<string, string>>({});
  const current = new Set(waitingArt.flatMap((item) => item.earlier?.asset_id ?? []));
  const chosen = Object.values(earlier).filter((id) => current.has(id));
  return (
    <>
      <ul className="card-list" aria-label="Rejected references">
        {waitingArt.map((item) => {
          const name = referenceName(item.reference);
          const first = item.earlier;
          const pick = (id: string) => setEarlier((all) => ({ ...all, [item.reference]: id }));
          const usesFirst = Boolean(first) && earlier[item.reference] === first?.asset_id;
          const version = { productionId, name };
          return (
            <li key={item.reference} className="info-card">
              <h3>{name}</h3>
              <div className="picture-versions">
                {first && (
                  <Version
                    {...version}
                    label="First version"
                    picture={first}
                    picked={usesFirst}
                    onPick={() => pick(first.asset_id)}
                  />
                )}
                <Version
                  {...version}
                  label={first ? "Second version" : "This picture"}
                  picture={item}
                  picked={!usesFirst}
                  onPick={() => pick("")}
                />
              </div>
            </li>
          );
        })}
      </ul>
      <p className="muted">New versions cost a little each. Filming follows the pictures you pick, in every shot.</p>
      <div className="inline-actions">
        <button
          type="button"
          className="primary-button"
          disabled={busy !== null}
          onClick={() => onProduce(waitingArt.map((item) => item.reference))}
        >
          Make new versions
        </button>
        <button
          type="button"
          className="secondary-button"
          disabled={busy !== null}
          onClick={() => onProduce([], [], chosen)}
        >
          Film with the picked {waitingArt.length === 1 ? "picture" : "pictures"}
        </button>
      </div>
    </>
  );
}
