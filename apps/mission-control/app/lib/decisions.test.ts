import { describe, expect, it } from "vitest";

import { byWhom, moreAbout, original, whatHappened, type Decision } from "./decisions";

const entry = (action: string, detail: object = {}, over: Partial<Decision> = {}): Decision => ({
  seq: 7,
  prev_hash: "",
  hash: "",
  at: "2026-12-26T10:00:00Z",
  actor: "console key",
  key_id: "1a2b3c4d5e6f",
  action,
  production_id: "film",
  detail: { title: "Paper Boat", ...detail },
  ...over,
});

describe("the words for a decision", () => {
  it.each([
    ["brief_locked", { cap_usd: 6, estimate_usd: 4.2 }, "Brief locked with a $6.00 cap", "Estimate $4.20"],
    ["cap_approved", { cap_usd: 9, previous_cap_usd: 6 }, "Cap changed from $6.00 to $9.00", ""],
    ["rights_overridden", { note: "I own it" }, "Rights review overruled", "“I own it”"],
    ["work_started", { work: "pipeline", cap_usd: 6, estimate_usd: 4 }, "Production started under a $6.00 cap", "Estimate $4.00"],
    ["work_started", { work: "shoot", carry_on: true, cap_usd: 6, spent_usd: 2 }, "Filming carried on under a $6.00 cap", "$2.00 spent so far"],
    ["work_started", { work: "new kind", cap_usd: null }, "Work started", ""],
    ["work_stopped", { work: "shoot", open_orders: 2 }, "Filming stopped", "2 already ordered"],
    ["work_stopped", { work: "qc", at_once: true, open_orders: 0 }, "Quality check stopped at once", ""],
    ["film_approved", { spent_usd: 4.5, cap_usd: 6 }, "Film approved, $4.50 spent", "Cap $6.00"],
    ["changes_requested", { notes: "Darker" }, "Film sent back for changes", "“Darker”"],
    ["act_approved", { act: 2, notes: "" }, "Act 2 approved", ""],
    ["act_changes_requested", { act: 2, notes: "Rain" }, "Act 2 sent back for changes", "“Rain”"],
    ["note_added", { notes: "Rain" }, "Note added for changes", "“Rain”"],
    ["changes_agreed", { agreed_usd: 1.5 }, "Changes agreed for $1.50", ""],
    ["brief_reopened", {}, "Brief opened again", ""],
    ["production_cancelled", {}, "Production cancelled", ""],
    ["production_moved", { to: "in_review" }, "Production moved to in review", ""],
    ["cleanup_started", { files: 3, bytes: 2_500_000 }, "Clean-up of 3 files started", "2.5 MB"],
    ["cleanup_started", { files: 3, automatic: true }, "Automatic clean-up of 3 files started", ""],
    ["cleanup_finished", { deleted: 2, failed: 1 }, "Clean-up finished: 2 files deleted", "1 could not be deleted"],
    ["history_pruned", { older_than_days: 90 }, "Event records older than 90 days removed", ""],
    ["production_trashed", {}, "Production moved to the trash", ""],
    ["production_untrashed", {}, "Production put back from the trash", ""],
    ["production_deleted", {}, "Production deleted for good", ""],
    ["production_deleted", { after_days: 30 }, "Production deleted for good after 30 days in the trash", ""],
    ["production_deleted", { came_with_backup: true }, "Production removed again after a restore", ""],
    [
      "production_files_deleted",
      { files: 12, kept: 1 },
      "12 files of a deleted production removed",
      "1 kept, because another production uses them",
    ],
    ["backup_started", {}, "Backup started", ""],
    ["backup_finished", { bytes: 1000 }, "Backup finished", "1.0 KB"],
    ["backup_failed", { error: "disk full" }, "Backup failed", "Disk full"],
    ["restore_test_started", {}, "Restore test started", ""],
    ["restore_test_finished", {}, "Restore test passed", ""],
    ["restore_test_failed", { error: "a file is damaged" }, "Restore test failed", "A file is damaged"],
    ["media_cleanup_set", { enabled: true, days: 30 }, "Automatic clean-up of finished films switched on, after 30 days", ""],
    ["media_cleanup_set", { enabled: false, days: 30 }, "Automatic clean-up of finished films switched off", ""],
    ["restore_started", {}, "Restore started", ""],
    ["restored", { backup: "b-1", carried_over: 4 }, "Backup b-1 restored", "4 older entries came with it"],
    ["restored", { backup: "b-1", carried_over: 0, log_problem: "entry 2 was changed" }, "Backup b-1 restored", "Its own log was not taken over: entry 2 was changed"],
    ["key_change_started", { change: "add", slot: "XAI-API-KEY" }, "Saving a new key (xAI video key): started", ""],
    ["key_change_failed", { change: "delete", slot: "XAI-API-KEY" }, "Deleting the key (xAI video key): failed", ""],
    ["spend_settings", { settings: { A: "1" } }, "Spending settings read at startup", ""],
    ["spend_settings", { settings: { STUDIO_MONTHLY_CAP_USD: "1" }, before: { STUDIO_MONTHLY_CAP_USD: "", B: "2" } }, "Spending settings read at startup", "Monthly cap in dollars: not set → 1, B: 2 → not set"],
    ["log_started", { note: "earlier decisions are not in it" }, "This log started", "Earlier decisions are not in it"],
    ["seal_renewed", {}, "The log was sealed again", ""],
    ["benchmark_started", {}, "Benchmark started", ""],
    ["carried_over", {}, "Entry from a restored backup", ""],
    ["something_new", {}, "Something new", ""],
  ])("%s %o", (action, detail, what, more) => {
    expect(whatHappened(entry(action, detail))).toBe(what);
    expect(moreAbout(entry(action, detail))).toBe(more);
  });

  it("names the key, never a person", () => {
    expect(byWhom(entry("x"))).toBe("by the console key");
    expect(byWhom(entry("x", {}, { actor: "the studio", key_id: "" }))).toBe("by the studio itself");
    expect(byWhom(entry("x", {}, { actor: "nobody (key check is off)", key_id: "" }))).toBe("without a key check");
  });

  it("opens an entry that came from a backup", () => {
    const inside = entry("brief_locked", { cap_usd: 6 }, { seq: 2 });
    expect(original(entry("carried_over", { entry: inside }))).toEqual({ ...inside, seq: 7 });
    const plain = entry("brief_locked");
    expect(original(plain)).toBe(plain);
  });
});
