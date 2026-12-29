"use client";

import { Fragment, useState } from "react";

import { Panel } from "../../../components/panel";
import { StatusBadge } from "../../../components/status";
import type { StudioAsset, StudioScene } from "../../../lib/api-client";
import { plainName } from "../../../lib/producer";
import { shotVerdictTone, takesByShot } from "../../../lib/studio";
import { RetakeReason } from "./retake-reason";
import { ShotPlayer } from "./shot-player";

const VERDICTS: Record<string, string> = {
  pass: "Passed",
  redo: "Redo",
  escalate: "Needs you",
};

type Order = NonNullable<StudioScene["shots"][number]["metadata"]["retake"]>;

/** Why there is, or will be, a new take of a shot. */
function NewTake({ order }: { order: Order }) {
  return (
    <details open>
      <summary>{order.by === "client" ? "A new take, as you asked" : "Why it gets a new take"}</summary>
      <RetakeReason why={order.why} wrong={order.wrong} fix={order.fix} keep={order.keep} method={order.method} />
    </details>
  );
}

export function ShotBoard({
  productionId,
  title,
  scenes,
  takes,
}: {
  productionId: string;
  title: string;
  scenes: StudioScene[];
  takes: StudioAsset[];
}) {
  const [watching, setWatching] = useState<string | null>(null);
  const filmed = takesByShot(takes);
  const shots = scenes.flatMap((scene) => scene.shots.map((shot) => ({ ...shot, scene: scene.title })));
  return (
    <Panel title="Script and shot board">
      {shots.length === 0 ? (
        <p className="muted">No shots yet. They appear once the script is written.</p>
      ) : (
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Shot board">
          <table className="studio-shot-board">
            <thead>
              <tr>
                <th scope="col">Shot</th>
                <th scope="col">Scene</th>
                <th scope="col">What we see</th>
                <th scope="col">Length</th>
                <th scope="col">Status</th>
                <th scope="col">Quality</th>
                <th scope="col">Video</th>
              </tr>
            </thead>
            <tbody>
              {shots.map((shot) => {
                const shotTakes = filmed.get(shot.id) ?? [];
                const open = watching === shot.id && shotTakes.length > 0;
                return (
                  <Fragment key={shot.id}>
                    <tr>
                      <td>{shot.id}</td>
                      <td>{shot.scene}</td>
                      <td>
                        {shot.description}
                        {shot.dialogue && <em> &ldquo;{shot.dialogue}&rdquo;</em>}
                        {shot.narration && <em> Narrator: &ldquo;{shot.narration}&rdquo;</em>}
                      </td>
                      <td>{shot.duration_s ? `${shot.duration_s} s` : ""}</td>
                      <td>{plainName(shot.status)}</td>
                      <td>
                        {shot.metadata.qc && (
                          <StatusBadge tone={shotVerdictTone(shot.metadata.qc.verdict)}>
                            {VERDICTS[shot.metadata.qc.verdict ?? ""] ?? "Not checked"}
                            {typeof shot.metadata.qc.overall === "number" ? ` ${shot.metadata.qc.overall}/10` : ""}
                          </StatusBadge>
                        )}
                      </td>
                      <td>
                        {shotTakes.length > 0 && (
                          <button
                            type="button"
                            className="secondary-button"
                            aria-expanded={open}
                            aria-label={`${open ? "Close" : "Watch"} shot ${shot.id}`}
                            onClick={() => setWatching(open ? null : shot.id)}
                          >
                            {open ? "Close" : "Watch"}
                          </button>
                        )}
                      </td>
                    </tr>
                    {shot.metadata.retake && (
                      <tr>
                        <td colSpan={7}>
                          <NewTake order={shot.metadata.retake} />
                        </td>
                      </tr>
                    )}
                    {open && (
                      <tr>
                        <td colSpan={7}>
                          <ShotPlayer productionId={productionId} title={title} shotId={shot.id} takes={shotTakes} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
