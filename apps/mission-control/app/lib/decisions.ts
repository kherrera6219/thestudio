import { formatFileSize } from "./format";
import { keyName, settingName } from "./names";
import { plainName } from "./producer";
import { usd } from "./studio";
import type { ApiSchemas } from "./types/api";

/** One line of the studio's own log of decisions, as `/v1/audit` gives it. */
export type Decision = ApiSchemas["Decision"];

const WORK: Record<string, string> = {
  pipeline: "Production",
  shoot: "Filming",
  qc: "Quality check",
  script: "Script writing",
  storyboard: "Storyboard",
  producer: "The Producer's answer",
  rights: "Rights check",
  picture: "Checking your picture",
  repair: "Changing a clip",
  language: "Another language",
  publishing: "Titles and hashtags",
  notes: "Reading the notes",
  render: "Cutting the film",
  benchmark: "Benchmark",
};

const KEY_CHANGES: Record<string, string> = {
  add: "Saving a new key",
  replace: "Replacing the key",
  delete: "Deleting the key",
  choose_model: "Changing the model",
};

/** A decision that came from a restored backup is stored whole inside another entry. */
export function original(entry: Decision): Decision {
  const inside = entry.action === "carried_over" ? entry.detail.entry : null;
  return inside && typeof inside === "object" ? { ...(inside as Decision), seq: entry.seq } : entry;
}

const text = (value: unknown): string => (typeof value === "string" ? value.trim() : "");
const money = (value: unknown): string => (typeof value === "number" ? usd(value) : "$0.00");

type Detail = Decision["detail"];

const workOf = (detail: Detail): string => WORK[text(detail.work)] ?? "Work";

function workStarted(detail: Detail): string {
  const cap = typeof detail.cap_usd === "number" ? ` under a ${usd(detail.cap_usd)} cap` : "";
  return `${workOf(detail)} ${detail.carry_on ? "carried on" : "started"}${cap}`;
}

function productionDeleted(detail: Detail): string {
  if (detail.came_with_backup) return "Production removed again after a restore";
  const after = typeof detail.after_days === "number" ? ` after ${detail.after_days} days in the trash` : "";
  return `Production deleted for good${after}`;
}

const keyChange = (how: string) => (detail: Detail) =>
  `${KEY_CHANGES[text(detail.change)] ?? "Changing the key"} (${keyName(text(detail.slot))}): ${how}`;

const CHOICES: Record<string, string> = {
  accept: "clip kept",
  change: "clip to be changed",
  refilm: "to be filmed new",
  leave_out: "left out of the film",
  put_back: "put back into the film",
};

/** The sentence of each kind of decision. */
const WORDS: Record<string, string | ((detail: Detail) => string)> = {
  brief_locked: (detail) => `Brief locked with a ${money(detail.cap_usd)} cap`,
  cap_approved: (detail) => `Cap changed from ${money(detail.previous_cap_usd)} to ${money(detail.cap_usd)}`,
  rights_overridden: "Rights review overruled",
  work_started: workStarted,
  work_stopped: (detail) => `${workOf(detail)} stopped${detail.at_once ? " at once" : ""}`,
  film_approved: (detail) => `Film approved, ${money(detail.spent_usd)} spent`,
  changes_requested: "Film sent back for changes",
  act_approved: (detail) => `Act ${String(detail.act)} approved`,
  act_changes_requested: (detail) => `Act ${String(detail.act)} sent back for changes`,
  note_added: "Note added for changes",
  film_note: (detail) => (text(detail.notes) ? "Notes for the whole film saved" : "Notes for the whole film removed"),
  clip_choice: (detail) => `Shot ${text(detail.shot)}: ${CHOICES[text(detail.choice)] ?? "a choice was made"}`,
  changes_agreed: (detail) => `Changes agreed for ${money(detail.agreed_usd)}`,
  brief_reopened: "Brief opened again",
  production_cancelled: "Production cancelled",
  production_trashed: "Production moved to the trash",
  production_untrashed: "Production put back from the trash",
  production_deleted: productionDeleted,
  production_files_deleted: (detail) => `${String(detail.files)} files of a deleted production removed`,
  production_moved: (detail) => `Production moved to ${text(detail.to).replaceAll("_", " ")}`,
  cleanup_started: (detail) =>
    `${detail.automatic ? "Automatic clean-up" : "Clean-up"} of ${String(detail.files)} files started`,
  cleanup_finished: (detail) => `Clean-up finished: ${String(detail.deleted)} files deleted`,
  history_pruned: (detail) => `Event records older than ${String(detail.older_than_days)} days removed`,
  backup_started: "Backup started",
  backup_finished: "Backup finished",
  restore_test_started: "Restore test started",
  restore_test_finished: "Restore test passed",
  restore_test_failed: "Restore test failed",
  media_cleanup_set: (detail) =>
    detail.enabled
      ? `Automatic clean-up of finished films switched on, after ${String(detail.days)} days`
      : "Automatic clean-up of finished films switched off",
  restore_started: "Restore started",
  restored: (detail) => `Backup ${text(detail.backup)} restored`,
  key_change_started: keyChange("started"),
  key_change_finished: keyChange("finished"),
  key_change_failed: keyChange("failed"),
  spend_settings: "Spending settings read at startup",
  log_started: "This log started",
  seal_renewed: "The log was sealed again",
  benchmark_started: "Benchmark started",
  carried_over: "Entry from a restored backup",
};

/** What was decided, in one plain sentence without its end: "Brief locked with a $6.00 cap". */
export function whatHappened({ action, detail }: Decision): string {
  const words = Object.hasOwn(WORDS, action) ? WORDS[action] : plainName(action);
  return typeof words === "string" ? words : words(detail);
}

/** "by the console key": the kind of key, never a person's name. */
export function byWhom({ actor }: Decision): string {
  if (actor === "the studio") return "by the studio itself";
  if (actor.startsWith("nobody")) return "without a key check";
  return `by the ${actor}`;
}

function settingsChanged(detail: Record<string, unknown>): string {
  const before = detail.before as Record<string, string> | undefined;
  const now = (detail.settings ?? {}) as Record<string, string>;
  if (!before) return "";
  return Object.keys(before)
    .map((name) => `${settingName(name)}: ${before[name] || "not set"} → ${now[name] || "not set"}`)
    .join(", ");
}

/** What to say about a number, when there is one. */
const ABOUT: [name: string, words: (value: number) => string][] = [
  ["open_orders", (value) => `${value} already ordered`],
  ["kept", (value) => `${value} kept, because another production uses them`],
  ["bytes", formatFileSize],
  ["failed", (value) => `${value} could not be deleted`],
  ["carried_over", (value) => `${value} older entries came with it`],
];

/** What only one kind of decision tells. */
function ownPart({ action, detail }: Decision): string {
  if (action === "work_started" && detail.carry_on) return `${money(detail.spent_usd)} spent so far`;
  if (action === "film_approved") return `cap ${money(detail.cap_usd)}`;
  return action === "spend_settings" ? settingsChanged(detail) : "";
}

const isNumber = (value: unknown): value is number => typeof value === "number";
const positive = (value: unknown): value is number => isNumber(value) && value > 0;

/** The numbers and words that belong to the decision. */
export function moreAbout(decision: Decision): string {
  const { action, detail } = decision;
  const logProblem = text(detail.log_problem);
  const said = text(detail.notes) || text(detail.note);
  const joined = [
    positive(detail.estimate_usd) && `estimate ${usd(detail.estimate_usd)}`,
    ownPart(decision),
    ...ABOUT.map(
      ([name, words]) => (name === "bytes" ? isNumber : positive)(detail[name]) && words(Number(detail[name])),
    ),
    logProblem && `its own log was not taken over: ${logProblem}`,
    said && (action === "log_started" ? said : `“${said}”`),
    text(detail.error),
  ]
    .filter(Boolean)
    .join(" · ");
  return joined.charAt(0).toUpperCase() + joined.slice(1);
}
