import { formatFileSize } from "./format";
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

/** What was decided, in one plain sentence without its end: "Brief locked with a $6.00 cap". */
export function whatHappened({ action, detail }: Decision): string {
  const work = WORK[text(detail.work)] ?? "Work";
  switch (action) {
    case "brief_locked":
      return `Brief locked with a ${money(detail.cap_usd)} cap`;
    case "cap_approved":
      return `Cap changed from ${money(detail.previous_cap_usd)} to ${money(detail.cap_usd)}`;
    case "rights_overridden":
      return "Rights review overruled";
    case "work_started":
      return `${work} ${detail.carry_on ? "carried on" : "started"}${
        typeof detail.cap_usd === "number" ? ` under a ${usd(detail.cap_usd)} cap` : ""
      }`;
    case "work_stopped":
      return `${work} stopped${detail.at_once ? " at once" : ""}`;
    case "film_approved":
      return `Film approved, ${money(detail.spent_usd)} spent`;
    case "changes_requested":
      return "Film sent back for changes";
    case "act_approved":
      return `Act ${String(detail.act)} approved`;
    case "act_changes_requested":
      return `Act ${String(detail.act)} sent back for changes`;
    case "note_added":
      return "Note added for changes";
    case "changes_agreed":
      return `Changes agreed for ${money(detail.agreed_usd)}`;
    case "brief_reopened":
      return "Brief opened again";
    case "production_cancelled":
      return "Production cancelled";
    case "production_trashed":
      return "Production moved to the trash";
    case "production_untrashed":
      return "Production put back from the trash";
    case "production_deleted":
      if (detail.came_with_backup) return "Production removed again after a restore";
      return typeof detail.after_days === "number"
        ? `Production deleted for good after ${detail.after_days} days in the trash`
        : "Production deleted for good";
    case "production_files_deleted":
      return `${String(detail.files)} files of a deleted production removed`;
    case "production_moved":
      return `Production moved to ${text(detail.to).replaceAll("_", " ")}`;
    case "cleanup_started":
      return `${detail.automatic ? "Automatic clean-up" : "Clean-up"} of ${String(detail.files)} files started`;
    case "cleanup_finished":
      return `Clean-up finished: ${String(detail.deleted)} files deleted`;
    case "history_pruned":
      return `Event records older than ${String(detail.older_than_days)} days removed`;
    case "backup_started":
      return "Backup started";
    case "backup_finished":
      return "Backup finished";
    case "restore_test_started":
      return "Restore test started";
    case "restore_test_finished":
      return "Restore test passed";
    case "restore_test_failed":
      return "Restore test failed";
    case "media_cleanup_set":
      return detail.enabled
        ? `Automatic clean-up of finished films switched on, after ${String(detail.days)} days`
        : "Automatic clean-up of finished films switched off";
    case "restore_started":
      return "Restore started";
    case "restored":
      return `Backup ${text(detail.backup)} restored`;
    case "key_change_started":
    case "key_change_finished":
    case "key_change_failed":
      return `${KEY_CHANGES[text(detail.change)] ?? "Changing the key"} ${text(detail.slot)}: ${action.slice("key_change_".length)}`;
    case "spend_settings":
      return "Spending settings read at startup";
    case "log_started":
      return "This log started";
    case "seal_renewed":
      return "The log was sealed again";
    case "benchmark_started":
      return "Benchmark started";
    case "carried_over":
      return "Entry from a restored backup";
    default: {
      const words = action.replaceAll("_", " ");
      return words.charAt(0).toUpperCase() + words.slice(1);
    }
  }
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
    .map((name) => `${name}: ${before[name] || "not set"} → ${now[name] || "not set"}`)
    .join(", ");
}

/** The numbers and words that belong to the decision. */
export function moreAbout({ action, detail }: Decision): string {
  const parts: string[] = [];
  if (typeof detail.estimate_usd === "number" && detail.estimate_usd > 0) {
    parts.push(`estimate ${usd(detail.estimate_usd)}`);
  }
  if (action === "work_started" && detail.carry_on) parts.push(`${money(detail.spent_usd)} spent so far`);
  if (action === "film_approved") parts.push(`cap ${money(detail.cap_usd)}`);
  if (typeof detail.open_orders === "number" && detail.open_orders > 0) {
    parts.push(`${detail.open_orders} already ordered`);
  }
  if (typeof detail.kept === "number" && detail.kept > 0) {
    parts.push(`${detail.kept} kept, because another production uses them`);
  }
  if (typeof detail.bytes === "number") parts.push(formatFileSize(detail.bytes));
  if (typeof detail.failed === "number" && detail.failed > 0) parts.push(`${detail.failed} could not be deleted`);
  if (typeof detail.carried_over === "number" && detail.carried_over > 0) {
    parts.push(`${detail.carried_over} older entries came with it`);
  }
  if (text(detail.log_problem)) parts.push(`its own log was not taken over: ${text(detail.log_problem)}`);
  if (action === "spend_settings") parts.push(settingsChanged(detail));
  const said = text(detail.notes) || text(detail.note);
  if (said) parts.push(action === "log_started" ? said : `“${said}”`);
  if (text(detail.error)) parts.push(text(detail.error));
  const joined = parts.filter(Boolean).join(" · ");
  return joined.charAt(0).toUpperCase() + joined.slice(1);
}
