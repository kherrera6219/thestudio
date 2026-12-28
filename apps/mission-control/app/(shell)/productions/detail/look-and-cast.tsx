"use client";

import { useEffect, useState } from "react";

import { Panel } from "../../../components/panel";
import {
  castFromLibrary,
  errorWords,
  getStudioLooks,
  pickStudioLook,
  searchStudioLibrary,
  setStudioSeries,
  studioAssetUrl,
  type StudioAsset,
  type StudioLibraryEntry,
  type StudioLook,
  type StudioProductionDetail,
} from "../../../lib/api-client";
import { OwnPictureForm } from "./own-picture-form";
import { referenceName } from "./rejected-references";

type Act = (label: string, work: () => Promise<unknown>) => void;
type Props = { production: StudioProductionDetail; busy: string | null; act: Act };

const FOLLOWED = new Set(["character_ref", "location_ref", "product_ref", "style_ref"]);
const CLOSED = new Set(["delivered", "cancelled"]);

/** The pictures the film follows now, one of each subject. */
function followed(assets: StudioAsset[]): StudioAsset[] {
  return assets.filter(
    (asset) => FOLLOWED.has(asset.role) && asset.metadata.art_review?.verdict !== "replaced",
  );
}

/** The look, the person's own pictures, and characters and places of earlier films. */
export function LookAndCast({ production, assets, busy, act }: Props & { assets: StudioAsset[] }) {
  if (CLOSED.has(production.status)) return null;
  const draft = production.status === "draft";
  return (
    <Panel
      title="Look and cast"
      description={
        draft
          ? "All of this is optional. What you leave open, the studio decides."
          : "Pictures and shots made from now on follow what you pick here. What is there already stays as it is."
      }
    >
      <LookPicker production={production} busy={busy} act={act} />
      <Followed productionId={production.production_id} pictures={followed(assets)} />
      <details>
        <summary>Add your own picture</summary>
        <OwnPictureForm production={production} busy={busy} act={act} />
      </details>
      <Library production={production} busy={busy} act={act} />
      {draft && <SeriesField production={production} busy={busy} act={act} />}
    </Panel>
  );
}

function LookPicker({ production, busy, act }: Props) {
  const [looks, setLooks] = useState<StudioLook[]>([]);
  useEffect(() => {
    let open = true;
    getStudioLooks()
      .then((found) => open && setLooks(found.looks))
      // Without the list the studio chooses, as it does when nothing is picked.
      .catch(() => undefined);
    return () => {
      open = false;
    };
  }, []);
  if (looks.length === 0) return null;
  const own = production.metadata.own_look ?? null;
  const pick = (id: string) => act("look", () => pickStudioLook(production.production_id, id));
  return (
    <section aria-label="Look">
      <h3>Look</h3>
      <ul className="look-tiles">
        <li>
          <button
            type="button"
            className="choice-tile"
            aria-pressed={!own}
            disabled={busy !== null}
            onClick={() => pick("")}
          >
            <span className="look-swatch" aria-hidden="true" />
            The studio chooses
          </button>
        </li>
        {looks.map((look) => (
          <li key={look.id}>
            <button
              type="button"
              className="choice-tile"
              title={look.words}
              aria-pressed={own?.preset === look.id}
              disabled={busy !== null}
              onClick={() => pick(look.id)}
            >
              <span
                className="look-swatch"
                aria-hidden="true"
                style={{ background: `linear-gradient(100deg, ${look.colors.join(", ")})` }}
              />
              {look.label}
            </button>
          </li>
        ))}
      </ul>
      {own?.asset_id && <p className="muted">The film follows your own sample: {own.look}</p>}
    </section>
  );
}

function Followed({ productionId, pictures }: { productionId: string; pictures: StudioAsset[] }) {
  if (pictures.length === 0) return null;
  return (
    <section aria-label="Pictures the film follows">
      <h3>Pictures the film follows</h3>
      <ul className="followed-pictures">
        {pictures.map((picture) => {
          const subject = String(picture.metadata.subject ?? "");
          const name = picture.role === "style_ref" ? "Your look" : referenceName(subject);
          return (
            <li key={picture.asset_id}>
              <figure>
                {/* eslint-disable-next-line @next/next/no-img-element -- served by the gateway, not a static file */}
                <img src={studioAssetUrl(productionId, picture.asset_id)} alt={name} loading="lazy" />
                <figcaption>{name}</figcaption>
              </figure>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Characters and places of earlier films, found by their words. */
function Library({ production, busy, act }: Props) {
  const { production_id: productionId } = production;
  const [words, setWords] = useState("");
  const [found, setFound] = useState<StudioLibraryEntry[] | null>(null);
  const [problem, setProblem] = useState("");
  const [picked, setPicked] = useState("");

  async function search() {
    setProblem("");
    try {
      setFound((await searchStudioLibrary(words)).filter((entry) => entry.production_id !== productionId));
    } catch (error) {
      setProblem(errorWords(error, "The library could not be read."));
    }
  }

  const use = (entry: StudioLibraryEntry) =>
    act("cast", async () => {
      setPicked("");
      await castFromLibrary(productionId, entry.asset_id);
      setPicked(`${entry.name} is in this film now.`);
    });
  return (
    <details onToggle={(event) => event.currentTarget.open && found === null && void search()}>
      <summary>Bring a character or place from an earlier film</summary>
      <p className="muted">
        They keep their picture, and a character also its description and voice. It costs nothing.
      </p>
      <form
        role="search"
        className="inline-actions"
        onSubmit={(event) => {
          event.preventDefault();
          void search();
        }}
      >
        <input
          type="search"
          aria-label="Search characters and places"
          placeholder="A name or a few words"
          maxLength={300}
          value={words}
          onChange={(event) => setWords(event.target.value)}
        />
        <button type="submit" className="secondary-button">
          Search
        </button>
      </form>
      {problem && (
        <p role="alert" className="video-actions-error">
          {problem}
        </p>
      )}
      <p role="status">{picked}</p>
      {found?.length === 0 && <p className="muted">No earlier film has a character or place that fits.</p>}
      <ul className="followed-pictures" aria-label="Characters and places">
        {(found ?? []).map((entry) => (
          <li key={entry.asset_id}>
            <figure>
              {/* eslint-disable-next-line @next/next/no-img-element -- served by the gateway, not a static file */}
              <img src={studioAssetUrl(entry.production_id, entry.asset_id)} alt={entry.name} loading="lazy" />
              <figcaption>
                <strong>{entry.name}</strong> <span className="muted">from {entry.production_title}</span>
              </figcaption>
            </figure>
            <button
              type="button"
              className="secondary-button"
              aria-label={`Use ${entry.name} in this film`}
              disabled={busy !== null}
              onClick={() => use(entry)}
            >
              Use
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}

function SeriesField({ production, busy, act }: Props) {
  const saved = String(production.brief.series ?? "");
  const [series, setSeries] = useState(saved);
  return (
    <details>
      <summary>{saved ? `Part of the series ${saved}` : "Make this an episode of a series"}</summary>
      <p className="muted">Films with the same series name share their look, their cast and their places.</p>
      <form
        className="inline-actions"
        onSubmit={(event) => {
          event.preventDefault();
          act("series", () => setStudioSeries(production.production_id, series.trim()));
        }}
      >
        <input
          aria-label="Name of the series"
          maxLength={120}
          value={series}
          onChange={(event) => setSeries(event.target.value)}
        />
        <button type="submit" className="secondary-button" disabled={busy !== null || series.trim() === saved}>
          Save
        </button>
      </form>
    </details>
  );
}
