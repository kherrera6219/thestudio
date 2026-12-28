"use client";

import { useRef, useState } from "react";

import { studioAssetUrl, type StudioTimelineRow } from "../../lib/api-client";

/**
 * The shots one after the other in this order and with these trims, as they were filmed.
 * Music, the narrator, captions and transitions come only with the new cut.
 */
export function TimelinePreview({ productionId, rows }: { productionId: string; rows: StudioTimelineRow[] }) {
  const [index, setIndex] = useState(0);
  const player = useRef<HTMLVideoElement | null>(null);
  const films = rows.filter((row) => !row.still);
  const row = films[Math.min(index, films.length - 1)];
  if (!row) return <p className="muted">There is no filmed shot to play.</p>;

  const next = () => setIndex((now) => (now + 1 < films.length ? now + 1 : now));
  return (
    <figure className="timeline-preview">
      <video
        key={`${row.shot_id} ${row.asset_id}`}
        ref={player}
        controls
        autoPlay
        aria-label="Preview of the shots"
        src={studioAssetUrl(productionId, row.asset_id)}
        onLoadedMetadata={(event) => {
          event.currentTarget.currentTime = row.in_s;
        }}
        onTimeUpdate={(event) => {
          if (event.currentTarget.currentTime < row.in_s + row.duration_s) return;
          if (index + 1 < films.length) next();
          else event.currentTarget.pause();
        }}
        onEnded={next}
      />
      <figcaption className="muted">
        Shot {rows.indexOf(row) + 1} of {rows.length}, without music, narrator and transitions.{" "}
        <button type="button" className="secondary-button" onClick={() => setIndex(0)}>
          From the start
        </button>
      </figcaption>
    </figure>
  );
}
