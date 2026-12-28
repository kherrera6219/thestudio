"use client";

import { useEffect, useState } from "react";

import { Icon } from "../../../components/icons";
import type { StudioRunningJob } from "../../../lib/api-client";
import { formatElapsed } from "../../../lib/format";

// Longer than the AI calls usually take, and shorter than the time after which they are given up.
const LONG_MS = 4 * 60_000;

/** One line of the list: who, what, and for how long. */
function CrewLine({ work, now }: { work: StudioRunningJob["crew"][number]; now: number }) {
  const { finished_at: finished } = work;
  const time = formatElapsed(work.started_at, finished ? new Date(finished).getTime() : now);
  return (
    <li className={finished ? "done" : "current"}>
      <span className="stage-dot">{finished && <Icon name="check" size={12} />}</span>
      <span>
        <strong>{work.agents.join(", ")}</strong>
        {work.doing && ` ${finished ? "finished" : "is"} ${work.doing}`}
        <span className="muted"> {finished ? `(${time})` : `(${time} so far)`}</span>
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
  const slow = Boolean(progress?.since) && now - new Date(progress?.since ?? "").getTime() > LONG_MS;
  return (
    <div className="job-progress">
      {progress && (
        <div className="job-progress-line">
          <progress max={100} value={progress.percent} aria-label="Script progress" />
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
          This part takes longer than usual. The studio is still waiting for the AI&apos;s answer, and it says so here if
          none comes.
        </p>
      )}
    </div>
  );
}
