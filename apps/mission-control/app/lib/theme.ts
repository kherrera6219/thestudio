/** The console is dark unless the person picks light or whatever Windows (or the browser) uses. */
export const THEME_KEY = "studio-theme";

export const THEMES = ["dark", "light", "system"] as const;
export type Theme = (typeof THEMES)[number];

export function asTheme(value: unknown): Theme {
  return value === "light" || value === "system" ? value : "dark";
}

export function readTheme(): Theme {
  try {
    return asTheme(window.localStorage.getItem(THEME_KEY));
  } catch {
    return "dark";
  }
}

export function applyTheme(theme: Theme): void {
  if (theme === "dark") {
    delete document.documentElement.dataset.theme;
  } else {
    document.documentElement.dataset.theme = theme;
  }
  try {
    window.localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Storage is blocked: the choice lasts until the page is reloaded.
  }
}

/** Runs in <head> before the first paint, so a saved choice never flashes dark first. */
export const THEME_SCRIPT = `try{var t=localStorage.getItem("${THEME_KEY}");if(t==="light"||t==="system")document.documentElement.dataset.theme=t}catch(e){}`;
