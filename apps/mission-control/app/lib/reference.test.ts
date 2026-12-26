import { describe, expect, it } from "vitest";

import { isOperatorAuthError, operatorRecoveryMessage } from "./operator-auth-error";
import { cleanReference, newReference, splitReference, withReference } from "./reference";

describe("the reference number", () => {
  it("can be read out, and is not the same twice", () => {
    const made = Array.from({ length: 200 }, newReference);
    for (const reference of made) expect(reference).toMatch(/^[2-9a-hjkmnp-tv-z]{4}(-[2-9a-hjkmnp-tv-z]{4}){2}$/);
    expect(new Set(made).size).toBe(200);
    expect(made.every((reference) => cleanReference(reference) === reference)).toBe(true);
  });

  it("goes behind the words once", () => {
    const shown = withReference("It broke", "a-1");
    expect(shown).toBe("It broke. Reference: a-1");
    expect(withReference(shown, "b-2")).toBe(shown);
    expect(withReference("It broke!", "")).toBe("It broke!");
    expect(withReference("", "a-1")).toBe("");
    expect(splitReference(shown)).toEqual(["It broke.", "a-1"]);
    expect(splitReference("It broke.")).toEqual(["It broke.", ""]);
  });

  it("stays when the console has better words for the error", () => {
    const shown = operatorRecoveryMessage("Operator authentication required. Reference: a-1");
    expect(shown).toMatch(/services are healthy\. Reference: a-1$/);
    expect(isOperatorAuthError(shown)).toBe(true);
  });
});
