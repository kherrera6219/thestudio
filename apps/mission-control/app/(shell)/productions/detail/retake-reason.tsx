/** Why a shot gets a new take: what did not work, the fix, and what stays. */
export type Reason = {
  why?: string;
  wrong?: string[];
  fix?: string;
  keep?: string;
  method?: string;
};

const METHODS: Record<string, string> = {
  change: "This clip is changed, and the rest of it stays as it is.",
  refilm: "The shot is filmed new.",
};

/** The text of one finding without its own full stop, so that a list of them reads as one. */
const bare = (text: string) => text.trim().replace(/[.;]+$/, "");

export function RetakeReason({ why, wrong = [], fix, keep, method }: Reason) {
  return (
    <dl className="retake-reason">
      {why && <Line name="Why">{why}</Line>}
      {wrong.length > 0 && <Line name="What did not work">{wrong.map(bare).join("; ")}.</Line>}
      {fix && <Line name="The fix">{fix}</Line>}
      {keep && <Line name="What stays">{keep}</Line>}
      {method && METHODS[method] && <Line name="How">{METHODS[method]}</Line>}
    </dl>
  );
}

function Line({ name, children }: { name: string; children: React.ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}
