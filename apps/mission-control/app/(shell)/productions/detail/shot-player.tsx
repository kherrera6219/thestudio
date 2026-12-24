"use client";

import { useState } from "react";

import { VideoActions } from "../../../components/video-actions";
import { studioAssetUrl, type StudioAsset } from "../../../lib/api-client";

/** One shot's takes, newest first on screen until the person picks another. */
export function ShotPlayer({
  productionId,
  title,
  shotId,
  takes,
}: {
  productionId: string;
  title: string;
  shotId: string;
  takes: StudioAsset[];
}) {
  // The take that was newest on opening stays on screen when another one arrives.
  const [pickedId, setPickedId] = useState(takes[takes.length - 1].asset_id);
  const index = Math.max(0, takes.findIndex((take) => take.asset_id === pickedId));
  const take = takes[index];
  const madeWith = [take.provider, take.model].filter(Boolean).join(" / ");

  return (
    <div className="shot-player" role="group" aria-label={`Shot ${shotId}`}>
      {takes.length > 1 && (
        <div className="filter-tabs" role="group" aria-label={`Takes of shot ${shotId}`}>
          {takes.map((item, position) => (
            <button
              key={item.asset_id}
              type="button"
              className={item === take ? "active" : ""}
              aria-pressed={item === take}
              onClick={() => setPickedId(item.asset_id)}
            >
              Take {position + 1}
            </button>
          ))}
        </div>
      )}
      <video
        key={take.asset_id}
        controls
        preload="metadata"
        aria-label={`Shot ${shotId}, take ${index + 1}`}
        src={studioAssetUrl(productionId, take.asset_id)}
      />
      {madeWith && <p className="muted">Made with {madeWith}</p>}
      <VideoActions
        key={`actions-${take.asset_id}`}
        productionId={productionId}
        assetId={take.asset_id}
        name={`${title} - shot ${shotId} take ${index + 1}`}
      />
    </div>
  );
}
