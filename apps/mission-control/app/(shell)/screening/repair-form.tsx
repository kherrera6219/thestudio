"use client";

import { useId, useState } from "react";

import { usd } from "../../lib/studio";

/** Say what should be different in one clip. The rest of it stays as it was filmed. */
export function RepairForm({
  number,
  price,
  locked,
  onRepair,
}: {
  number: number;
  price: number;
  locked: boolean;
  onRepair: (instruction: string) => void;
}) {
  const id = useId();
  const [words, setWords] = useState("");
  return (
    <details>
      <summary>Fix something in shot {number}</summary>
      <form
        className="shot-form"
        onSubmit={(event) => {
          event.preventDefault();
          onRepair(words.trim());
        }}
      >
        <div className="field">
          <label htmlFor={id}>What should be different</label>
          <input
            id={id}
            maxLength={1000}
            placeholder="Make the lamp blue"
            value={words}
            onChange={(event) => setWords(event.target.value)}
          />
        </div>
        <p className="muted">
          Best for one small thing. The clip goes to Google&apos;s video model and comes back as a new take; the one you
          have stays. Watch the new one before you cut the film again.
        </p>
        <div className="inline-actions">
          <button type="submit" className="secondary-button" disabled={locked || words.trim().length < 3}>
            Change the clip (about {usd(price)})
          </button>
        </div>
      </form>
    </details>
  );
}
