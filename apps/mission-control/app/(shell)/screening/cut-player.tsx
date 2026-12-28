"use client";

import { useRef } from "react";

import { SystemMessage } from "../../components/status";
import { VideoActions } from "../../components/video-actions";
import {
  chapterTimestamp,
  studioAssetUrl,
  studioMasterLabel,
  studioProvenanceUrl,
  type StudioMaster,
  type StudioShot,
} from "../../lib/api-client";
import { masterShots, timelineSegments } from "../../lib/studio";

type CutPlayerProps = {
  productionId: string;
  title: string;
  master: StudioMaster;
  plannedShots: StudioShot[];
  chapterIssues: string[];
};

/** One rendered cut: the video, ways to jump around in it, and what was measured. */
export function CutPlayer({ productionId, title, master, plannedShots, chapterIssues }: CutPlayerProps) {
  const playerRef = useRef<HTMLVideoElement | null>(null);
  const chapters = master.metadata.chapters ?? [];
  const timeline = timelineSegments(masterShots(master, plannedShots));

  function seek(seconds: number) {
    if (playerRef.current) {
      playerRef.current.currentTime = seconds;
    }
  }

  return (
    <div className="screening-player">
      <video
        ref={playerRef}
        controls
        preload="metadata"
        src={studioAssetUrl(productionId, master.asset_id)}
        style={{ maxWidth: "100%", maxHeight: "70vh", background: "#000" }}
      />
      <VideoActions
        productionId={productionId}
        assetId={master.asset_id}
        name={`${title} - ${studioMasterLabel(master)}`}
      />
      {timeline.length > 0 && (
        <div className="studio-timeline" role="group" aria-label="Shot timeline">
          {timeline.map((segment) => (
            <button
              key={segment.shotId}
              type="button"
              className="secondary-button"
              style={{ flexGrow: Math.max(segment.durationS, 0.5) }}
              title={`${segment.shotId}: ${segment.label}`}
              onClick={() => seek(segment.startS)}
            >
              {segment.shotId}
            </button>
          ))}
        </div>
      )}
      {chapters.length > 0 && (
        <div className="studio-timeline" role="group" aria-label="Chapters">
          {chapters.map((chapter) => (
            <button
              key={`${chapter.start_s}-${chapter.title}`}
              type="button"
              className="secondary-button"
              onClick={() => seek(chapter.start_s)}
            >
              {chapterTimestamp(chapter.start_s)} {chapter.title}
            </button>
          ))}
        </div>
      )}
      {chapterIssues.length > 0 && (
        <SystemMessage tone="warning" title="YouTube chapters">
          {chapterIssues.join("; ")}
        </SystemMessage>
      )}
      <Measured productionId={productionId} master={master} />
    </div>
  );
}

/** What the render measured, and what a viewer is told about how the film was made. */
function Measured({ productionId, master }: { productionId: string; master: StudioMaster }) {
  const { provenance, measurements, technical_issues: issues, captions_too_fast: fast } = master.metadata;
  return (
    <>
      <dl className="card-meta">
        <div>
          <dt>Length</dt>
          <dd>{master.duration_s?.toFixed(1) ?? "?"} s</dd>
        </div>
        <div>
          <dt>Size</dt>
          <dd>
            {master.width}x{master.height}
          </dd>
        </div>
        <div>
          <dt>Loudness</dt>
          <dd>{measurements?.integrated_lufs ?? "?"} LUFS</dd>
        </div>
      </dl>
      {provenance?.disclosure ? (
        <SystemMessage tone="info" title={`AI label: ${provenance.disclosure.label}`}>
          {provenance.disclosure.how}{" "}
          <a
            href={studioProvenanceUrl(productionId, master.asset_id)}
            target="_blank"
            rel="noreferrer"
          >
            View provenance
          </a>
        </SystemMessage>
      ) : (
        <SystemMessage tone="warning" title="No provenance">
          Render this cut again so it carries its provenance and AI label before approval.
        </SystemMessage>
      )}
      {issues?.length ? (
        <SystemMessage tone="warning" title="Technical check">
          {issues.join("; ")}
        </SystemMessage>
      ) : (
        <p className="muted">Technical check passed.</p>
      )}
      {Boolean(fast?.length) && (
        <SystemMessage tone="info" title="Some captions go by fast">
          Most people can&apos;t read these in time. Ask for a longer shot or a shorter line:{" "}
          {fast?.map((line) => `“${line}”`).join(", ")}
        </SystemMessage>
      )}
    </>
  );
}
