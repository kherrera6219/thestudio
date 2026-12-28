import { Icon } from "../../../components/icons";
import { stageHint, stageIndex, STAGES } from "../../../lib/producer";

export function StageBar({ status }: { status: string }) {
  const current = stageIndex(status);
  if (current < 0) {
    return null;
  }
  const hint = stageHint(status);
  return (
    <div className="stages">
      <ol className="stage-bar" aria-label="Production stages">
        {STAGES.map((stage, index) => {
          const done = index < current || status === "delivered";
          return (
            <li
              key={stage}
              className={done ? "done" : index === current ? "current" : undefined}
              aria-current={index === current ? "step" : undefined}
            >
              <span className="stage-dot">{done ? <Icon name="check" size={12} /> : index + 1}</span>
              {stage}
              {done && <span className="sr-only"> (done)</span>}
            </li>
          );
        })}
      </ol>
      {hint && <p className="muted">{hint}</p>}
    </div>
  );
}
