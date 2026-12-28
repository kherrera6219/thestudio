/** What a film is made to look like: its look, own pictures, and the cast of earlier films. */
import type { ApiSchemas } from "../types/api";
import { productionPath } from "./productions";
import { fetchJson, missionApiUrl, postJson } from "./request";

export type StudioLooks = ApiSchemas["Looks"];
export type StudioLook = ApiSchemas["LookChoice"];
export type StudioCameraChoice = ApiSchemas["CameraChoice"];
export type StudioLibraryEntry = ApiSchemas["ReferenceHit"];
export type StudioPictureKind = "character" | "location" | "product" | "style";

// The rights check looks at the picture before it is stored.
const RIGHTS_CHECK_MS = 180_000;

export async function getStudioLooks(): Promise<StudioLooks> {
  return fetchJson<StudioLooks>(missionApiUrl("/v1/studio/looks"));
}

/** Follow a ready-made look, or with "" the studio's own again. */
export async function pickStudioLook(productionId: string, lookId: string): Promise<void> {
  await postJson(productionPath(productionId, "/look"), { look_id: lookId });
}

export async function addStudioPicture(
  productionId: string,
  picture: { kind: StudioPictureKind; name: string; picture_base64: string; rights_confirmed: boolean },
): Promise<void> {
  await postJson(productionPath(productionId, "/own-picture"), picture, RIGHTS_CHECK_MS);
}

/** Characters and places of all films, newest first, or those that fit the words. */
export async function searchStudioLibrary(words: string): Promise<StudioLibraryEntry[]> {
  const query = new URLSearchParams({ limit: "50", ...(words.trim() ? { q: words.trim() } : {}) });
  const found = await fetchJson<ApiSchemas["ReferenceResults"]>(
    missionApiUrl(`/v1/studio/references?${query.toString()}`),
  );
  return found.results;
}

/** Use a character or place of an earlier film in this one. It costs nothing. */
export async function castFromLibrary(productionId: string, assetId: string): Promise<void> {
  await postJson(productionPath(productionId, "/cast"), { asset_id: assetId });
}

/** Make the film an episode of a series, or with "" none. */
export async function setStudioSeries(productionId: string, series: string): Promise<void> {
  await postJson(productionPath(productionId, "/series"), { series });
}
