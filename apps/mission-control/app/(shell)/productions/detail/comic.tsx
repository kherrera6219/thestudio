import { studioAssetUrl, type StudioFrame, type StudioShot } from "../../../lib/api-client";

export const MAX_PANELS = 12;

/** How many pictures the comic of a shot usually takes. The studio's estimate counts them the same way. */
export function usualPages({ duration_s: seconds }: StudioShot): number {
  const panels = Math.min(MAX_PANELS, Math.max(3, Math.round((seconds ?? 0) * (2 / 3))));
  return Math.ceil(panels / 4);
}

/** Whether every page is there and shows the panels as they read now. */
export function comicDrawn(shot: StudioShot, frame: StudioFrame | undefined): boolean {
  const pages = frame?.comic?.pages ?? [];
  const now = shot.metadata.panels ?? [];
  return (
    now.length > 0 &&
    pages.every((page) => page.asset_id) &&
    pages.flatMap((page) => page.panels ?? []).join("\n") === now.join("\n")
  );
}

/** A shot as comic pages, each panel with its words below. */
export function ComicPages({
  productionId,
  shot,
  frame,
  title,
}: {
  productionId: string;
  shot: StudioShot;
  frame: StudioFrame | undefined;
  title: string;
}) {
  const drawn = comicDrawn(shot, frame);
  const pages = (frame?.comic?.pages ?? []).filter((page) => page.asset_id);
  const panels = shot.metadata.panels ?? [];
  return (
    <div className="comic">
      {pages.length > 0 && (
        <div className={drawn ? "comic-pages" : "comic-pages is-old"}>
          {pages.map((page, index) => {
            const first = pages.slice(0, index).reduce((sum, { panels: before = [] }) => sum + before.length, 1);
            const last = first + (page.panels?.length ?? 1) - 1;
            return (
              <figure key={page.asset_id}>
                {/* eslint-disable-next-line @next/next/no-img-element -- served by the gateway, not a static file */}
                <img
                  src={studioAssetUrl(productionId, page.asset_id ?? "")}
                  alt={`${title}, panels ${first} to ${last}`}
                  loading="lazy"
                />
                <figcaption className="muted">
                  Panels {first} to {last}
                </figcaption>
              </figure>
            );
          })}
        </div>
      )}
      {pages.length > 0 && !drawn && (
        <p role="status">The shot has changed since this was drawn. Draw the comic again to see it.</p>
      )}
      {panels.length > 0 && (
        <ol className="comic-words" aria-label={`${title}, panel by panel`}>
          {panels.map((text, index) => (
            <li key={index}>{text}</li>
          ))}
        </ol>
      )}
    </div>
  );
}
