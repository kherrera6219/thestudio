"use client";

import { Panel } from "../../../components/panel";
import { VideoActions } from "../../../components/video-actions";
import { studioAssetUrl, type StudioAsset, type StudioProductionDetail } from "../../../lib/api-client";

type Draft = NonNullable<StudioProductionDetail["metadata"]["draft"]>;

/** Every clip in order, rejected ones too, so an unfinished film can be watched at any time. */
export function DraftFilm({
  production,
  takes,
  busy,
  onMake,
}: {
  production: StudioProductionDetail;
  takes: StudioAsset[];
  busy: string | null;
  onMake: () => void;
}) {
  const clips = takes.filter((take) => take.shot_id && take.uri.startsWith("s3://"));
  if (production.status !== "in_production" || clips.length === 0) {
    return null;
  }
  const { production_id: productionId, title, metadata, running_job: job } = production;
  const draft = metadata.draft?.asset_id ? metadata.draft : null;
  const behind = draft !== null && clips.some((clip) => clip.created_at > (draft.at ?? ""));
  const words = draft ? "Make a new draft" : "Make a draft";
  return (
    <Panel title="Watch the draft" description="All clips so far in one video. It is not the finished film.">
      {draft?.asset_id && (
        <>
          <video
            key={draft.asset_id}
            className="draft-film"
            controls
            preload="metadata"
            aria-label="Draft of the film"
            src={studioAssetUrl(productionId, draft.asset_id)}
          />
          <DraftFacts draft={draft} />
          <VideoActions productionId={productionId} assetId={draft.asset_id} name={`${title} - draft`} />
        </>
      )}
      {(draft === null || behind) && (
        <div className="inline-actions">
          <button
            type="button"
            className="secondary-button"
            disabled={busy !== null || Boolean(job)}
            onClick={onMake}
          >
            {busy === "draft" ? "Joining the clips..." : words}
          </button>
          <span className="muted">{behind ? "There are newer clips. " : ""}This costs nothing.</span>
        </div>
      )}
    </Panel>
  );
}

function DraftFacts({ draft }: { draft: Draft }) {
  const facts = [
    ["In it although the quality check sent them back", draft.rejected],
    ["Shown as a still picture", draft.stills],
    ["Not in it yet", draft.missing],
  ] as const;
  return facts.map(([words, shots]) =>
    shots?.length ? (
      <p key={words} className="muted">
        {words}: {shots.length === 1 ? "shot" : "shots"} {shots.join(", ")}.
      </p>
    ) : null,
  );
}
