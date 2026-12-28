/** The films: the list, one production and its run, the screening and the changes. */
import { languageName } from "../languages";
import { plainName } from "../producer";
import type { ApiSchemas } from "../types/api";
import { fetchJson, missionApiUrl, postJson } from "./request";

// ---------------------------------------------------------------------------
// Studio productions: screening (build-out PR 7)
// ---------------------------------------------------------------------------

export type StudioProduction = ApiSchemas["Production"];

export type StudioMaster = ApiSchemas["Asset"];

export type StudioMasters = ApiSchemas["Masters"];

export type StudioFinalReview = ApiSchemas["FinalReview"];

/** The tab label for a master: a cutdown's own label, else its platform and shape. */
export function studioMasterLabel(master: StudioMaster): string {
  if (master.metadata.act) {
    const title = master.metadata.act.title ? `: ${master.metadata.act.title}` : "";
    return `Act ${master.metadata.act.number}${title}`;
  }
  if (master.metadata.trailer) {
    return "Trailer";
  }
  if (master.metadata.cutdown?.label) {
    return `${master.metadata.cutdown.label} ${master.metadata.aspect_ratio ?? ""}`.trim();
  }
  const shape = `${plainName(master.metadata.platform ?? master.role)} ${master.metadata.aspect_ratio ?? ""}`.trim();
  return master.metadata.language ? `${shape} in ${languageName(master.metadata.language)}` : shape;
}

/** "m:ss" (or "h:mm:ss") for a chapter start. */
export function chapterTimestamp(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const secs = String(whole % 60).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${secs}` : `${minutes}:${secs}`;
}

/** A production as a list shows it: without its brief and reports. */
export type StudioProductionEntry = ApiSchemas["ProductionEntry"];

export type ProductionPage = Omit<ApiSchemas["ProductionPage"], "count">;

export type ProductionFilters = {
  /** One status, or several with commas. */
  status?: string;
  /** Words in the title or the idea. */
  query?: string;
  trash?: boolean;
};

/** One page of short entries, newest activity first. */
export async function listStudioProductions({
  status,
  query,
  trash,
  limit = 50,
  cursor,
}: ProductionFilters & { limit?: number; cursor?: string | null } = {}): Promise<ProductionPage> {
  const params = new URLSearchParams({ summary: "true", limit: String(limit) });
  if (status) params.set("status", status);
  if (query?.trim()) params.set("q", query.trim());
  if (trash) params.set("trash", "true");
  if (cursor) params.set("cursor", cursor);
  const page = await fetchJson<Partial<ProductionPage>>(missionApiUrl(`/v1/productions?${params.toString()}`));
  const productions = page.productions ?? [];
  return {
    productions,
    total: page.total ?? productions.length,
    status_counts: page.status_counts ?? {},
    next_cursor: page.next_cursor ?? null,
  };
}

/** Move a production to the trash. Refused while the studio works on it. */
export async function trashStudioProduction(productionId: string): Promise<ApiSchemas["TrashedProduction"]> {
  return fetchJson<ApiSchemas["TrashedProduction"]>(productionPath(productionId), { method: "DELETE" });
}

/** Take a production out of the trash, as it was. */
export async function restoreStudioProduction(productionId: string): Promise<StudioProduction> {
  return fetchJson<StudioProduction>(productionPath(productionId, "/restore"), { method: "POST" });
}

/** Remove a production that is in the trash. This cannot be undone. */
export async function deleteStudioProductionForGood(productionId: string): Promise<void> {
  await fetchJson(productionPath(productionId, "/delete-for-good"), { method: "POST" });
}

/** The whole production as one zip file, made while it downloads. */
export function studioExportUrl(productionId: string): string {
  return productionPath(productionId, "/export");
}

export async function getStudioMasters(productionId: string): Promise<StudioMasters> {
  return fetchJson<StudioMasters>(
    missionApiUrl(`/v1/productions/${encodeURIComponent(productionId)}/masters`),
  );
}

export function studioAssetUrl(productionId: string, assetId: string): string {
  return missionApiUrl(
    `/v1/productions/${encodeURIComponent(productionId)}/assets/${encodeURIComponent(assetId)}/content`,
  );
}

export function studioProvenanceUrl(productionId: string, assetId: string): string {
  return missionApiUrl(
    `/v1/productions/${encodeURIComponent(productionId)}/masters/${encodeURIComponent(assetId)}/provenance`,
  );
}

export async function reviewStudioProduction(
  productionId: string,
  decision: "approve" | "changes",
  notes: string,
  masterAssetId?: string,
): Promise<StudioProduction> {
  return fetchJson<StudioProduction>(
    missionApiUrl(`/v1/productions/${encodeURIComponent(productionId)}/review`),
    {
      method: "POST",
      body: JSON.stringify({ decision, notes, master_asset_id: masterAssetId ?? null }),
    },
  );
}

// ---------------------------------------------------------------------------
// Studio console: running a production (build-out PR 9)
// ---------------------------------------------------------------------------

export type StudioShot = ApiSchemas["Shot"];

export type StudioScene = ApiSchemas["Scene"];

/** The last slow step did not get to its end, and nothing has run since. */
export type StudioStepProblem = ApiSchemas["StepProblem"];

export type StudioRunningJob = ApiSchemas["RunningJob"];

export type StudioProductionDetail = ApiSchemas["ProductionDetail"];

/** One decision the Producer asks for, shown as a card with options to pick. */
export type StudioProducerQuestion = ApiSchemas["ProducerQuestion"];

/** The conversation saved on the production: `metadata.producer`. */
export type StudioProducerConversation = ApiSchemas["ProducerConversation"];

export type StudioAsset = ApiSchemas["Asset"];

/** The plan made before the script: `metadata.direction`. */
export type StudioCreativePlan = ApiSchemas["Direction"];

/** A reference image the Art Reviewer rejected twice; the shoot waits for a person. */
export type StudioArtDecision = ApiSchemas["ShootDecision"] & {
  reference: string;
  asset_id: string;
  art_review: true;
  issues: string[];
};

/** A reference with no picture, after trying; nothing is filmed until a person decides. */
export type StudioMissingReference = ApiSchemas["ShootDecision"] & { reference: string; missing: true };

export type StudioRunState = ApiSchemas["RunState"];

export type StudioFixPlan = ApiSchemas["FixPlan"];

export type StudioPlannedShot = ApiSchemas["PlannedShot"];

export type StudioClipChoice = "accept" | "change" | "refilm" | "leave_out" | "put_back";

export type StudioSpend = ApiSchemas["Spend"];

export type StudioProviders = ApiSchemas["Providers"];

export function productionPath(productionId: string, suffix = ""): string {
  return missionApiUrl(`/v1/productions/${encodeURIComponent(productionId)}${suffix}`);
}


/** The studio took a slow step on. It goes on when the page is closed; the production shows how it goes. */
export type StudioStepStarted = ApiSchemas["StepStarted"];

export function startStep(productionId: string, suffix: string, body: unknown): Promise<StudioStepStarted> {
  return fetchJson<StudioStepStarted>(productionPath(productionId, suffix), {
    method: "POST",
    body: JSON.stringify(body),
    headers: { Prefer: "respond-async" },
    // It reaches the studio also when the page is closed right after the press.
    keepalive: true,
    timeoutMs: 30_000,
  });
}

export async function createStudioProduction(title: string): Promise<StudioProduction> {
  return postJson<StudioProduction>(missionApiUrl("/v1/productions"), { title }, 30_000);
}

export async function getStudioProduction(productionId: string): Promise<StudioProductionDetail> {
  return fetchJson<StudioProductionDetail>(productionPath(productionId));
}

export async function sendProducerMessage(
  productionId: string,
  message: string,
  answers: Record<string, string> = {},
): Promise<StudioStepStarted> {
  return startStep(productionId, "/producer", { message, answers });
}

export async function reviewStudioRights(productionId: string): Promise<StudioStepStarted> {
  return startStep(productionId, "/rights-review", {});
}

export async function lockStudioBrief(
  productionId: string,
  costCapUsd: number,
  rightsOverrideNote?: string,
): Promise<StudioProductionDetail> {
  return postJson(productionPath(productionId, "/lock-brief"), {
    cost_cap_usd: costCapUsd,
    ...(rightsOverrideNote ? { rights_override_note: rightsOverrideNote } : {}),
  }, 30_000);
}

/** With `notes` the script that is there is changed as they say; without, a new one is written. */
export async function writeStudioScript(productionId: string, notes = ""): Promise<StudioStepStarted> {
  return startStep(productionId, "/script", notes ? { notes } : {});
}

export async function approveStudioEstimate(productionId: string, costCapUsd: number): Promise<StudioProduction> {
  return postJson(productionPath(productionId, "/approve-estimate"), { cost_cap_usd: costCapUsd }, 30_000);
}

/**
 * Start or continue the run. `redoReferences` names references to make again first, and
 * `filmWithout` the ones to go without. `usePictures` names earlier versions to film with.
 */
export async function startStudioProduction(
  productionId: string,
  redoReferences: string[] = [],
  filmWithout: string[] = [],
  usePictures: string[] = [],
): Promise<ApiSchemas["RunStarted"]> {
  return postJson(
    productionPath(productionId, "/produce"),
    {
      ...(redoReferences.length > 0 ? { redo_references: redoReferences } : {}),
      ...(filmWithout.length > 0 ? { film_without: filmWithout } : {}),
      ...(usePictures.length > 0 ? { use_pictures: usePictures } : {}),
    },
    30_000,
  );
}

/** Join the clips there are into one video to watch. It costs nothing. */
export async function makeStudioDraft(productionId: string): Promise<StudioStepStarted> {
  return startStep(productionId, "/draft", {});
}

/** What carrying on films, why, and what it costs. Nothing is changed or paid. */
export async function getStudioFixPlan(productionId: string): Promise<StudioFixPlan> {
  return postJson<StudioFixPlan>(productionPath(productionId, "/fix-plan"), {}, 30_000);
}

/** What the client wants of one clip. Nothing is filmed or paid until the next run. */
export async function chooseStudioClip(
  productionId: string,
  shotId: string,
  choice: StudioClipChoice,
  note: string,
): Promise<ApiSchemas["ClipChoice"]> {
  return postJson(productionPath(productionId, `/shots/${encodeURIComponent(shotId)}/choice`), { choice, note });
}

/** A note that everyone who films or checks a clip follows from now on. */
export async function setStudioFilmNote(productionId: string, text: string): Promise<ApiSchemas["FilmNote"]> {
  return postJson(productionPath(productionId, "/film-note"), { text });
}

/** Start nothing new. `now` also gives up on what was already sent. */
export async function stopStudioRun(productionId: string, now = false): Promise<ApiSchemas["StopAccepted"]> {
  return postJson(productionPath(productionId, "/stop"), { now });
}

export async function getStudioRunState(productionId: string): Promise<StudioRunState> {
  return fetchJson<StudioRunState>(productionPath(productionId, "/produce"));
}

export type StudioAssetList = { assets: StudioAsset[]; total: number };

async function readAssets(productionId: string, query: string, atMost: number): Promise<StudioAssetList> {
  const assets: StudioAsset[] = [];
  let total = 0;
  let cursor = "";
  do {
    const limit = Math.min(1000, atMost - assets.length);
    const from = cursor && `&cursor=${encodeURIComponent(cursor)}`;
    const page = await fetchJson<ApiSchemas["AssetPage"]>(
      productionPath(productionId, `/assets?limit=${limit}${query}${from}`),
    );
    assets.push(...(page.assets ?? []));
    total = page.total ?? assets.length;
    cursor = page.next_cursor ?? "";
  } while (cursor && assets.length < atMost);
  return { assets, total };
}

/** The newest `atMost` files of a production, and how many it has. */
export function listStudioAssets(productionId: string, atMost = 200): Promise<StudioAssetList> {
  return readAssets(productionId, "", atMost);
}

/** Every filmed take. A long film has more of them than one page holds. */
export async function listStudioTakes(productionId: string): Promise<StudioAsset[]> {
  return (await readAssets(productionId, "&kind=video", Number.MAX_SAFE_INTEGER)).assets;
}

export async function getStudioSpend(): Promise<StudioSpend> {
  return fetchJson<StudioSpend>(missionApiUrl("/v1/studio/spend"));
}

export async function getStudioProviders(): Promise<StudioProviders> {
  return fetchJson<StudioProviders>(missionApiUrl("/v1/studio/providers"));
}

export type StudioStatusSheet = ApiSchemas["StatusSheet"];

export async function getStudioStatusSheet(productionId: string): Promise<StudioStatusSheet> {
  return fetchJson<StudioStatusSheet>(productionPath(productionId, "/status-sheet"));
}

/** What the person decided about a film, as a text they can keep. */
export async function getStudioCreativeRecord(
  productionId: string,
): Promise<ApiSchemas["CreativeRecord"]> {
  return fetchJson(productionPath(productionId, "/creative-record"));
}

// ---------------------------------------------------------------------------
// Features: per-act screenings (build-out PR 13)
// ---------------------------------------------------------------------------

export type StudioActs = ApiSchemas["ActScreenings"];

export async function getStudioActs(productionId: string): Promise<StudioActs> {
  return fetchJson<StudioActs>(productionPath(productionId, "/acts"));
}

export async function reviewStudioAct(
  productionId: string,
  act: number,
  decision: "approve" | "changes",
  notes: string,
): Promise<ApiSchemas["ReviewedProduction"]> {
  return postJson(productionPath(productionId, `/acts/${act}/review`), { decision, notes }, 30_000);
}

// ---------------------------------------------------------------------------
// Changes from the screening notes
// ---------------------------------------------------------------------------

export type StudioChangeKind = StudioChange["kind"];

export type StudioChange = ApiSchemas["ChangeItem"];

export type StudioChangePlan = ApiSchemas["ChangePlan"];

export type StudioChanges = ApiSchemas["ChangeState"];

export async function getStudioChanges(productionId: string): Promise<StudioChanges> {
  return fetchJson<StudioChanges>(productionPath(productionId, "/changes"));
}

/** Have the Director turn the open notes, and `notes` if given, into a priced plan. */
export async function planStudioChanges(productionId: string, notes = ""): Promise<StudioStepStarted> {
  return startStep(productionId, "/changes", { notes });
}

export async function applyStudioChanges(
  productionId: string,
  planId: string,
  items: string[],
): Promise<ApiSchemas["ChangesStarted"]> {
  return postJson(productionPath(productionId, "/apply-changes"), { plan_id: planId, items }, 30_000);
}
