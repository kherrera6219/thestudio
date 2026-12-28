/** Words and values for the Producer conversation: titles, answers and the brief in plain language. */

import type { StudioProducerQuestion, StudioProductionDetail } from "./api-client";
import { usd } from "./studio";

const TITLE_WORDS = 6;
const TITLE_CHARS = 60;

/** A working title from the first words of an idea. The Producer may suggest a better one. */
export function workingTitle(idea: string): string {
  const firstSentence = idea.trim().split(/[.!?\n]/)[0].trim();
  const words = firstSentence.split(/\s+/).filter(Boolean).slice(0, TITLE_WORDS).join(" ");
  const title = words.slice(0, TITLE_CHARS).replace(/[\s,;:-]+$/, "");
  return title ? title[0].toUpperCase() + title.slice(1) : "Untitled";
}

const ideaKey = (productionId: string) => `studio-idea:${productionId}`;

/** Hand the idea typed on Home or Productions to the conversation it opens. */
export function keepIdea(productionId: string, idea: string): void {
  try {
    window.sessionStorage.setItem(ideaKey(productionId), idea);
  } catch {
    // Storage is blocked: the person types the idea again in the conversation.
  }
}

/** Read the idea once, so a reload does not send it again. */
export function takeIdea(productionId: string): string {
  try {
    const idea = window.sessionStorage.getItem(ideaKey(productionId)) ?? "";
    window.sessionStorage.removeItem(ideaKey(productionId));
    return idea;
  } catch {
    return "";
  }
}

const NAMES: Record<string, string> = {
  photoreal: "Lifelike",
  stylized: "Stylized",
  animation: "Animation",
  narrative: "Story",
  explainer: "Explainer",
  faceless_channel: "Faceless channel",
  ad: "Ad",
  music_video: "Music video",
  tiktok: "TikTok",
  youtube: "YouTube",
  youtube_shorts: "YouTube Shorts",
  instagram_reels: "Instagram Reels",
  facebook: "Facebook",
  facebook_reels: "Facebook Reels",
  film_master: "Film master",
};

export function plainName(value: string): string {
  const known = NAMES[value.trim().toLowerCase()];
  if (known) {
    return known;
  }
  // Codes such as IN_REVIEW come from the services in capitals.
  const spaced = value.trim().replace(/_/g, " ");
  const text = spaced === spaced.toUpperCase() ? spaced.toLowerCase() : spaced;
  return text ? text[0].toUpperCase() + text.slice(1) : "";
}

/** "Short (Recommended) — 15 seconds to 3 minutes" becomes a name and a detail line. */
export function optionParts(option: string): { name: string; detail: string } {
  const [name, ...rest] = option.replace(/\s*\(recommended\)/i, "").split(" — ");
  return { name: plainName(name), detail: rest.join(", ") };
}

export function questionOptions(question: StudioProducerQuestion): string[] {
  const options = (question.options ?? []).filter((option) => option.trim());
  if (options.length > 0) {
    return options;
  }
  return question.recommended_default ? [question.recommended_default] : [];
}

export function suggestedOption(question: StudioProducerQuestion): string {
  const wanted = (question.recommended_default ?? "").trim().toLowerCase();
  return questionOptions(question).find((option) => option.trim().toLowerCase() === wanted) ?? "";
}

/** The message that carries picked answers, as the person would say it. */
export function answersMessage(questions: StudioProducerQuestion[], answers: Record<string, string>): string {
  return questions
    .filter((question) => answers[question.id])
    .map((question) => `${question.question} ${optionParts(answers[question.id]).name}`)
    .join("\n");
}

export function runtimeText(seconds: unknown): string {
  const total = Math.round(Number(seconds));
  if (!Number.isFinite(total) || total <= 0) {
    return "";
  }
  if (total < 60) {
    return `${total} seconds`;
  }
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  return rest ? `${minutes} min ${rest} s` : `${minutes} ${minutes === 1 ? "minute" : "minutes"}`;
}

export type BriefLine = { key: string; label: string; value: string };

const BRIEF_FIELDS: Array<[key: string, label: string]> = [
  ["logline", "The idea"],
  ["content_type", "Kind of video"],
  ["target_runtime_s", "Length"],
  ["visual_style", "Look"],
  ["tone", "Tone"],
  ["audience", "Who it is for"],
  ["platforms", "Where it goes"],
];

const CHOICE_FIELDS = new Set(["content_type", "visual_style", "platforms"]);

/** The brief as a person reads it. An empty value means the Producer still needs it. */
export function briefLines(brief: Record<string, unknown>): BriefLine[] {
  return BRIEF_FIELDS.map(([key, label]) => {
    const raw = brief[key];
    if (key === "target_runtime_s") {
      return { key, label, value: runtimeText(raw) };
    }
    const values = (Array.isArray(raw) ? raw : [raw]).filter((item) => item !== null && item !== undefined);
    const names = values.map((item) => (CHOICE_FIELDS.has(key) ? plainName(String(item)) : String(item).trim()));
    return { key, label, value: names.filter(Boolean).join(", ") };
  });
}

/** A round cap with a fifth of headroom for retakes. */
export function suggestedCap(estimateUsd: number | null | undefined): number | null {
  return estimateUsd && estimateUsd > 0 ? Math.ceil(estimateUsd * 1.2) : null;
}

export const STAGES = ["Brief", "Script", "Shoot", "Screen", "Delivered"] as const;

/** Index into STAGES of the step the production is on; -1 when it was cancelled. */
export function stageIndex(status: string): number {
  return ["draft", "brief_locked", "in_production", "in_review", "delivered"].indexOf(status);
}

/** What moves a production on to the next stage, for the people who look for it in the stage bar. */
export function stageHint(status: string): string | null {
  switch (status) {
    case "draft":
      return "To reach Script, finish the brief with the Producer, check it and lock it.";
    case "brief_locked":
      return "To reach Shoot, have the script written, read it and press Start filming.";
    case "in_production":
      return "Screen opens by itself when the cut is ready.";
    case "in_review":
      return "To reach Delivered, approve the cut in the screening room.";
    case "delivered":
      return "To publish it, get titles, descriptions and hashtags in the screening room.";
    default:
      return null;
  }
}

/** How the last script attempt ended, as stored on the production. */
export function scriptStatus(metadata: Record<string, unknown>): string {
  const script = metadata.script as { status?: unknown } | null | undefined;
  const status = typeof script?.status === "string" ? script.status : "";
  // Approving the estimate clears the hold and leaves the script record as it was.
  return status === "needs_approval" && !metadata.cost_hold ? "ready" : status;
}

type Progress = {
  shots: number;
  running: boolean;
  stopped: boolean;
  artWaiting: number;
  notesWaiting?: boolean;
  refused?: boolean;
  interrupted?: boolean;
  stopping?: boolean;
  stoppedByYou?: boolean;
  writing?: string | null;
};

type Budget = Pick<StudioProductionDetail, "cost_estimate_usd" | "cost_cap_usd">;

function whileWriting(budget: Budget, { stopping, writing, shots }: Progress): string {
  if (stopping) {
    return "I've told the writers to stop.";
  }
  if (writing) {
    return `The writers are at work. Right now: ${writing}. This takes a few minutes, and it goes on if you close the page.`;
  }
  const cap = usd(budget.cost_cap_usd);
  if (shots === 0) {
    return `The brief is locked and I'll keep us under ${cap}. Next, the writers turn it into a script and a storyboard, and I'll bring you the shot list before anything is filmed.`;
  }
  return `The script is in: ${shots} ${shots === 1 ? "shot" : "shots"}, about ${usd(budget.cost_estimate_usd)} against your ${cap} cap. Read it through below. If it feels right, press Start filming. That is when most of the money is spent.`;
}

function askForEyes(count: number): string {
  const [images, them] = count === 1 ? ["a reference image", "it"] : [`${count} reference images`, "them"];
  return `I need your eye on ${images} before we film. The Art Reviewer turned ${them} down twice, so it's your call.`;
}

function whileFilming(state: Progress): string {
  if (state.notesWaiting && !state.running) {
    return "I have your notes. Open the screening room to see which shots they change and what that costs. Nothing is filmed until you agree.";
  }
  if (state.artWaiting > 0) {
    return askForEyes(state.artWaiting);
  }
  if (state.stopping) {
    return "I've told the studio to stop. Nothing new is started, and what is finished stays.";
  }
  if (state.running) {
    return "We're shooting. I'll keep this page up to date, and you don't need to stay on it.";
  }
  if (state.interrupted) {
    return "The studio stopped in the middle of the last run. What was made is safe, and we pick up from there.";
  }
  if (state.stoppedByYou) {
    return "The studio has stopped, as you asked. What was made is safe, and we go on whenever you like.";
  }
  if (state.refused) {
    return "We can't film right now. The video service turned our orders down, and the note below says why. The script and the pictures are safe.";
  }
  return state.stopped
    ? "The shoot has stopped before the cut was finished. Below is what happens next and what it costs. Nothing is filmed or paid until you press Carry on."
    : "Checking on the shoot.";
}

/** What the Producer tells the person once the brief is locked. */
export function producerUpdate(production: Budget & Pick<StudioProductionDetail, "status">, state: Progress): string {
  switch (production.status) {
    case "brief_locked":
      return whileWriting(production, state);
    case "in_production":
      return whileFilming(state);
    case "in_review":
      return "The cut is ready for you. Watch it in the screening room, then approve it or tell me what to change.";
    case "delivered":
      return "This one is delivered. The finished files are in the screening room.";
    case "cancelled":
      return "This production was cancelled. Nothing more will be made or spent on it.";
    default:
      return "";
  }
}
