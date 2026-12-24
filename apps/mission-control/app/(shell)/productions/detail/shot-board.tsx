import { Panel } from "../../../components/panel";
import { StatusBadge } from "../../../components/status";
import type { StudioScene } from "../../../lib/api-client";
import { plainName } from "../../../lib/producer";
import { shotVerdictTone } from "../../../lib/studio";

const VERDICTS: Record<string, string> = { pass: "Passed", redo: "Redo", escalate: "Needs you" };

export function ShotBoard({ scenes }: { scenes: StudioScene[] }) {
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
              </tr>
            </thead>
            <tbody>
              {shots.map((shot) => (
                <tr key={shot.id}>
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
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
