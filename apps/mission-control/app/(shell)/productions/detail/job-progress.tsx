"use client";

import { useEffect, useState } from "react";

import { Icon } from "../../../components/icons";
import type { StudioRunningJob } from "../../../lib/api-client";
import { formatElapsed, formatSeconds } from "../../../lib/format";

type Work = StudioRunningJob["crew"][number];

/** Well past its usual time. The studio gives a call up by itself later. */
function isSlow({ finished_at: finished, started_at: started, usual_s: usual }: Work, now: number): boolean {
  return !finished && usual !== null && (now - new Date(started).getTime()) / 1000 > Math.max(2 * usual, usual + 60);
}

const BARS: Record<string, string> = { script: "Script progress", pipeline: "Film progress", storyboard: "Storyboard progress" };

/** One line of the list: who, what, and for how long. */
function CrewLine({ work, now }: { work: Work; now: number }) {
  const { finished_at: finished } = work;
  const time = formatElapsed(work.started_at, finished ? new Date(finished).getTime() : now);
  const usual = work.usual_s ? `, usually about ${formatSeconds(work.usual_s)}` : "";
  return (
    <li className={finished ? "done" : "current"}>
      <span className="stage-dot">{finished && <Icon name="check" size={12} />}</span>
      <span>
        <strong>{work.agents.join(", ")}</strong>
        {work.doing && ` ${finished ? "finished" : "is"} ${work.doing}`}
        <span className="muted"> {finished ? `(${time})` : `(${time} so far${usual})`}</span>
      </span>
    </li>
  );
}

/** How far a job is and who works on it. The clock ticks between the answers, so a long call never looks stuck. */
export function JobProgress({ job }: { job: StudioRunningJob }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const { progress, crew } = job;
  const slow = crew.some((work) => isSlow(work, now));
  return (
    <div className="job-progress">
      {progress && (
        <div className="job-progress-line">
          <progress max={100} value={progress.percent} aria-label={BARS[job.kind] ?? "Progress"} />
          <strong>About {progress.percent}%</strong>
        </div>
      )}
      <p className="muted">Working for {formatElapsed(job.started_at, now)}.</p>
      {crew.length > 0 && (
        <ul className="crew-work" aria-label="What the crew is doing">
          {crew.map((work, index) => (
            <CrewLine key={`${work.started_at} ${index}`} work={work} now={now} />
          ))}
        </ul>
      )}
      {slow && (
        <p>
          One step takes longer than usual. The studio is still waiting for the AI&apos;s answer, and gives up by itself if
          none comes.
        </p>
      )}
    </div>
  );
}
