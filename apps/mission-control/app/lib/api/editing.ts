/** What a person changes on a film by hand: single shots, the storyboard and the cut. */
import type { ApiSchemas } from "../types/api";
import { fetchJson, postJson } from "./request";
import { getStudioProduction, productionPath, startStep, type StudioStepStarted } from "./productions";

export type StudioFrame = ApiSchemas["StoryboardFrame"];

/** The fields of a shot a person may change. Only what is given changes. */
export type StudioShotEdit = Partial<{
  description: string;
  camera: string;
  dialogue: string;
  narration: string;
  duration_s: number;
  /** Empty texts have the panels planned again. */
  panels: string[];
  voice_notes: string;
  sound_notes: string;
  music_notes: string;
  setting_notes: string;
  setting_matters: boolean;
  clip_notes: string;
}>;

export type StudioLanguage = ApiSchemas["LanguageReport"];

/** Subtitles in another language and, with `dub`, the film with its narrator speaking it. */
export async function makeStudioLanguage(
  productionId: string,
  language: string,
  dub: boolean,
): Promise<StudioStepStarted> {
  return startStep(productionId, "/language", { language, dub });
}

export type StudioPublishing = ApiSchemas["PublishingReport"];

export type StudioPost = ApiSchemas["PostIdea"];

/** Suggest titles, descriptions and hashtags. Nothing is posted. */
export async function suggestStudioPublishing(productionId: string, wish: string): Promise<StudioStepStarted> {
  return startStep(productionId, "/publishing", { wish });
}

/** Wait until nothing works on the film any more. Null when the page was left. */
export async function untilIdle(productionId: string, open: () => boolean) {
  while (open()) {
    await new Promise((resolve) => window.setTimeout(resolve, 3_000));
    const film = await getStudioProduction(productionId).catch(() => null);
    if (film && !film.running_job) return film;
  }
  return null;
}

// The rights check reads the new words before anything is stored.
const RIGHTS_CHECK_MS = 180_000;

export async function editStudioShot(
  productionId: string,
  shotId: string,
  edit: StudioShotEdit,
): Promise<ApiSchemas["ShotEdited"]> {
  return postJson(productionPath(productionId, "/edit-shot"), { shot_id: shotId, ...edit }, RIGHTS_CHECK_MS);
}

/** Draw what is missing, or with `shotIds` those shots again. `comic`: as strips of panels. Each picture is paid. */
export async function drawStudioStoryboard(
  productionId: string,
  { shotIds = [], comic = false }: { shotIds?: string[]; comic?: boolean } = {},
): Promise<StudioStepStarted> {
  return startStep(productionId, "/storyboard/generate", {
    ...(shotIds.length ? { shot_ids: shotIds, redraw: true } : {}),
    ...(comic ? { comic } : {}),
  });
}

export type StudioTimeline = ApiSchemas["Timeline"];

export type StudioTimelineRow = ApiSchemas["TimelineRow"];

/** The film as it would be cut now. Refused before the film was cut for the first time. */
export async function getStudioTimeline(productionId: string): Promise<StudioTimeline> {
  return fetchJson<StudioTimeline>(productionPath(productionId, "/timeline"));
}

/** Cut the film this way. No rows at all bring the studio's own cut back. It costs nothing. */
export async function cutStudioFilmAgain(
  productionId: string,
  rows: StudioTimelineRow[],
  music: { level_db: number; duck: boolean },
): Promise<void> {
  const items = rows.map(({ shot_id, asset_id, in_s, duration_s, enter, enter_s }) => ({
    shot_id,
    asset_id,
    in_s,
    duration_s,
    enter,
    enter_s,
  }));
  await postJson(productionPath(productionId, "/timeline"), { items, music }, 60_000);
}

/** The cut as a project for Premiere Pro and DaVinci Resolve, one zip file. */
export function studioEditorExportUrl(productionId: string): string {
  return productionPath(productionId, "/export/editors");
}

/** Change one thing in a shot's clip. It is paid like filming its seconds; the clip before stays. */
export async function repairStudioShot(
  productionId: string,
  shotId: string,
  instruction: string,
): Promise<StudioStepStarted> {
  return startStep(productionId, "/repair-shot", { shot_id: shotId, instruction });
}
