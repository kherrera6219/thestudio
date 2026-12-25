"use client";

import { useSyncExternalStore } from "react";

import { isElectron } from "./electron-bridge";

const neverChanges = () => () => {};

/**
 * Whether the page runs in the desktop app. False while React matches the page to the
 * server's HTML, which cannot know: calling isElectron() while rendering makes the two
 * differ, and React then throws the page away and draws it again.
 */
export function useIsElectron(): boolean {
  return useSyncExternalStore(neverChanges, isElectron, () => false);
}
