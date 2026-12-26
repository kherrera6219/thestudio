/**
 * Who the app is, and how it was started. main.ts loads this first: the name decides where
 * the app's data is, and nothing may ask for that folder before.
 */
import path from "path";
import { app } from "electron";

/**
 * Product name, and therefore the user-data folder. Electron otherwise names
 * the folder after package.json "name" (mission-control), which is not where
 * the docs point operators for logs, nor where the uninstaller's "Remove
 * everything" deletes app data ($APPDATA\${PRODUCT_NAME} in installer.nsh).
 * Must run before anything calls app.getPath("userData").
 */
export const PRODUCT_NAME = "theStudio Console";

app.setName(PRODUCT_NAME);
app.setPath("userData", path.join(app.getPath("appData"), PRODUCT_NAME));

export const isDev = process.env.ELECTRON_DEV === "1";
export const isE2E = process.env.ELECTRON_E2E === "1";
/** Launched by "Start with Windows": come up in the tray, no window. */
export const startHidden = process.argv.includes("--hidden");

/**
 * Registry value name for "Start with Windows". Must match the value the NSIS
 * finish page writes (build/installer.nsh) and the appId electron-builder uses
 * as the AppUserModelID, so the app and the installer see one setting.
 */
export const AUTOSTART_NAME = "com.thestudio.console";
