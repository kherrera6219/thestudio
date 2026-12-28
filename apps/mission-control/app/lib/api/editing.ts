/** What a person changes on a film by hand: single shots, the storyboard and the cut. */
import type { ApiSchemas } from "../types/api";
import { postJson } from "./request";
import { productionPath, startStep, type StudioStepStarted } from "./productions";

export type StudioFrame = ApiSchemas["StoryboardFrame"];

/** The fields of a shot a person may change. Only what is given changes. */
export type StudioShotEdit = Partial<{
  description: string;
  camera: string;
  dialogue: string;
  narration: string;
  duration_s: number;
}>;

// The rights check reads the new words before anything is stored.
const RIGHTS_CHECK_MS = 180_000;

export async function editStudioShot(
  productionId: string,
  shotId: string,
  edit: StudioShotEdit,
): Promise<ApiSchemas["ShotEdited"]> {
  return postJson(productionPath(productionId, "/edit-shot"), { shot_id: shotId, ...edit }, RIGHTS_CHECK_MS);
}

/** Draw what is missing, or with `shotIds` those frames again. Each picture is paid. */
export async function drawStudioStoryboard(productionId: string, shotIds: string[] = []): Promise<StudioStepStarted> {
  return startStep(productionId, "/storyboard/generate", shotIds.length ? { shot_ids: shotIds, redraw: true } : {});
}
