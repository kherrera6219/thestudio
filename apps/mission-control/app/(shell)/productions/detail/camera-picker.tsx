"use client";

import { useEffect, useState } from "react";

import { getStudioLooks, type StudioCameraChoice } from "../../../lib/api-client";

/** What each choice does to the frame, drawn. Missing ones show the plain frame. */
const DRAWN: Record<string, string> = {
  wide: "M8 26 L24 6 L40 26",
  normal: "M14 26 L24 6 L34 26",
  portrait: "M19 26 L24 6 L29 26",
  macro: "M24 10 a6 6 0 1 0 0.1 0 M29 21 L36 28",
  still: "M18 16 h12",
  "push-in": "M6 6 L18 13 M42 6 L30 13 M6 26 L18 19 M42 26 L30 19",
  "pull-out": "M18 12 L6 5 h6 M30 20 L42 27 h-6",
  pan: "M8 16 h30 m-6 -5 l6 5 l-6 5",
  "tilt-up": "M24 27 v-21 m-5 6 l5 -6 l5 6",
  tracking: "M6 24 h34 m-5 -4 l5 4 l-5 4 M20 14 a4 4 0 1 0 0.1 0",
  orbit: "M10 18 a14 7 0 1 0 14 -8 m4 -4 l-4 4 l4 4",
  "crane-up": "M8 27 L36 7 m-8 0 h8 v7",
  handheld: "M6 18 l6 -6 l6 9 l6 -10 l6 9 l6 -6 l6 4",
};

/** The camera line of a shot, put together from a lens and a move that were picked by picture. */
export function CameraPicker({ onPick }: { onPick: (words: string) => void }) {
  const [choices, setChoices] = useState<StudioCameraChoice[]>([]);
  const [picked, setPicked] = useState<{ lens?: string; move?: string }>({});
  useEffect(() => {
    let open = true;
    getStudioLooks()
      .then((found) => open && setChoices(found.camera))
      // The camera can still be written in words.
      .catch(() => undefined);
    return () => {
      open = false;
    };
  }, []);
  if (choices.length === 0) return null;

  function pick(choice: StudioCameraChoice) {
    const next = { ...picked, [choice.group]: choice.id };
    setPicked(next);
    const words = [next.lens, next.move].flatMap((id) => choices.find((one) => one.id === id)?.words ?? []);
    onPick(words.join(", "));
  }

  return (
    <>
      {(["lens", "move"] as const).map((group) => (
        <div key={group} role="group" aria-label={group === "lens" ? "Lens" : "Camera movement"} className="camera-tiles">
          {choices
            .filter((choice) => choice.group === group)
            .map((choice) => (
              <button
                key={choice.id}
                type="button"
                className="choice-tile"
                title={choice.words}
                aria-pressed={picked[group] === choice.id}
                onClick={() => pick(choice)}
              >
                <svg viewBox="0 0 48 32" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2">
                  <rect x="1" y="1" width="46" height="30" rx="3" strokeOpacity="0.35" />
                  <path d={DRAWN[choice.id] ?? ""} />
                </svg>
                {choice.label}
              </button>
            ))}
        </div>
      ))}
    </>
  );
}
