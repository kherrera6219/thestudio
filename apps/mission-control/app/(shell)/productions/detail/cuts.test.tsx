import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { StudioProductionDetail } from "../../../lib/api-client";
import { asset, production } from "../../../lib/test/fixtures";
import { Cuts } from "./cuts";

type Flow = NonNullable<StudioProductionDetail["metadata"]["flow"]>;

const cut = (n: number, change: Partial<NonNullable<Flow["cuts"]>[number]> = {}) => ({
  before: `s${n}`,
  after: `s${n + 1}`,
  before_asset: `a${n}`,
  after_asset: `a${n + 1}`,
  verdict: "flows",
  why: "",
  end_earlier_s: 0,
  start_later_s: 0,
  join: "",
  shot: "",
  fix: "",
  ...change,
});

function show(flow: Flow | undefined, takes = [asset("a1")]) {
  return render(<Cuts production={production({ metadata: { flow } }) as StudioProductionDetail} takes={takes} />);
}

describe("how the shots join", () => {
  it("shows nothing before anybody has looked", () => {
    expect(show(undefined).container).toBeEmptyDOMElement();
    expect(show({ status: "checked", cuts: [] }).container).toBeEmptyDOMElement();
  });

  it("says that all is well in one line", () => {
    show({ at: "2099-01-01", status: "checked", cuts: [cut(1), cut(2)] });
    expect(screen.getByText("All shots run together.")).toBeVisible();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("says what was done at each cut, and what costs money", () => {
    show({
      at: "2099-01-01",
      status: "checked",
      cuts: [
        cut(1),
        cut(2, { verdict: "trim", why: "The catch is seen twice.", end_earlier_s: 0.8, start_later_s: 0.4 }),
        cut(3, { verdict: "soften", why: "Night falls.", join: "black" }),
        cut(4, { verdict: "soften", why: "A new place.", join: "fade" }),
        cut(5, { verdict: "retake", why: "The ball waits for the receiver.", shot: "s6", fix: "x" }),
      ],
    });
    expect(screen.getByText("Run together without a change: 1 of 5 cuts.")).toBeVisible();
    const [trim, black, fade, retake] = within(screen.getByRole("list")).getAllByRole("listitem");
    expect(trim).toHaveTextContent("Trimmed for free: shot s2 ends 0.8 s earlier and shot s3 starts 0.4 s later.");
    expect(black).toHaveTextContent("it goes through black");
    expect(fade).toHaveTextContent("Softened for free with a fade");
    expect(retake).toHaveTextContent("The ball waits for the receiver. Shot s6 needs a new take.");
  });

  it("says when cuts were not looked at", () => {
    show({ status: "not_checked", reason: "stopped at cap" }, [asset("a1", { shot_id: "s1", uri: "s3://b/a" })]);
    expect(screen.getByText("Not every cut was looked at: stopped at cap.")).toBeVisible();
    expect(screen.getByText(/There are newer clips/)).toBeVisible();
  });
});
