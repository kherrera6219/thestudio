/** The settings file of the installed studio: made at the first start, kept up to date after. */
import fs from "fs";
import path from "path";
import { app, BrowserWindow, dialog, ipcMain } from "electron";

import { sentence, settingProblems } from "../app/lib/settings-check";
import { desktopC2paMount } from "./c2pa-certs";
import { quit } from "./desktop-state";
import { generateEnvFile, releaseModelDefaults, upsertEnvValues, type LlmProviderKeys } from "./env-generator";
import { imageTag, secretCipher, stackPaths } from "./installation";
import { logLine, masker } from "./logs";
import { secretValues } from "./redact";
import { protectSecrets, readBackendEnv } from "./secrets";
import { replaceKnownPasswords } from "./service-passwords";
import { upgradeSettings } from "./settings-upgrade";
import { hideStatusWindow, report, showStatusWindow, stepReport } from "./status-window";
import { desktopTlsMounts } from "./tls-certs";
import { SETUP_WIZARD_CHANNELS } from "./wizard-ipc-channels";

/** The keys the person entered, or null when they closed the window: the app then quits. */
async function runFirstRunWizard(): Promise<LlmProviderKeys | null> {
  return new Promise((resolve) => {
    const wizardWindow = new BrowserWindow({
      width: 640,
      height: 680,
      resizable: false,
      frame: false,
      backgroundColor: "#0d1117",
      webPreferences: {
        preload: path.join(__dirname, "setup-preload.js"),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    });
    void wizardWindow.loadFile(path.join(__dirname, "setup-wizard.html"));

    let entered: LlmProviderKeys | null = null;
    const handleSubmit = (
      _event: unknown,
      keys: { gemini: string; openai: string; anthropic: string },
    ) => {
      entered = {
        gemini: keys.gemini || undefined,
        openai: keys.openai || undefined,
        anthropic: keys.anthropic || undefined,
      };
      wizardWindow.close();
    };
    const handleQuit = () => wizardWindow.close();
    // Every way out ends here, also Alt+F4 and a crashed window.
    wizardWindow.on("closed", () => {
      ipcMain.removeListener(SETUP_WIZARD_CHANNELS.SUBMIT, handleSubmit);
      ipcMain.removeListener(SETUP_WIZARD_CHANNELS.QUIT, handleQuit);
      resolve(entered);
    });
    ipcMain.on(SETUP_WIZARD_CHANNELS.SUBMIT, handleSubmit);
    ipcMain.on(SETUP_WIZARD_CHANNELS.QUIT, handleQuit);
  });
}

/**
 * Returns a ready-to-use backend .env, running the first-run wizard only when
 * none exists. Values that must track the INSTALLED app, not the day of first
 * install, are refreshed on every start: the image tag (an upgraded app runs
 * the images released with it), the output folder, and the TLS
 * certificate folders (kept with the user's data, never in the install folder).
 * `beforeStart` looks after the certificates, before anything reads them.
 */
export async function ensureBackendConfigured(beforeStart: () => Promise<void>): Promise<string | null> {
  const { deployDir, envPath } = stackPaths();
  const templatePath = path.join(deployDir, "..", ".env.example");
  if (!fs.existsSync(envPath)) {
    if (!fs.existsSync(templatePath)) {
      report({ step: "configure", failed: true, detail: "Bundled configuration template is missing.",
        log: `.env.example not found at ${templatePath}` });
      return null;
    }
    stepReport("configure", "First run: choose an AI provider key…");
    hideStatusWindow();
    const llmKeys = await runFirstRunWizard();
    if (!llmKeys) {
      logLine("the first-run window was closed; quitting");
      quit();
      return null;
    }
    showStatusWindow();
    generateEnvFile({ templatePath, outputEnvPath: envPath, llmKeys });
    stepReport("configure", "Generated a private configuration with fresh secrets.", 0.5);
  }

  // First, so that the copies an upgrade keeps hold no readable keys.
  protectBackendKeys(envPath, templatePath);
  if (fs.existsSync(templatePath)) upgradeBackendSettings(envPath, templatePath);

  await beforeStart();
  const tlsMounts = desktopTlsMounts(app.getPath("userData"));
  // Delivered production output lives with the user's data, not in the install
  // folder: the uninstaller removes that folder (taking the output with it),
  // and an all-users install under Program Files cannot write there at all.
  const missionOutput = path.join(app.getPath("userData"), "output");
  fs.mkdirSync(missionOutput, { recursive: true });
  const legacyOutput = path.join(deployDir, "..", "output");
  try {
    if (fs.existsSync(legacyOutput) && fs.readdirSync(missionOutput).length === 0) {
      fs.cpSync(legacyOutput, missionOutput, { recursive: true, errorOnExist: false });
    }
  } catch (error) {
    console.warn("Could not copy earlier mission output into the user data folder:", error);
  }
  upsertEnvValues(envPath, {
    FACTORY_IMAGE_TAG: imageTag(),
    MISSION_OUTPUT_HOST_ROOT: missionOutput,
    COMPOSE_PROJECT_DIR: deployDir,
    ...tlsMounts,
    // Someone who keeps a signer in a folder of their own has set this already.
    ...(/^STUDIO_C2PA_DIR=\S/m.test(fs.readFileSync(envPath, "utf-8"))
      ? {}
      : desktopC2paMount(app.getPath("userData"))),
    // Model defaults ship with the release; refresh them like the image tag.
    ...(fs.existsSync(templatePath) ? releaseModelDefaults(templatePath) : {}),
  });
  // An older version's file has no password for what came later, or still a public default.
  if (fs.existsSync(templatePath)) {
    const renewed = replaceKnownPasswords(envPath, templatePath, secretCipher);
    if (renewed.length) logLine(`new random passwords for: ${renewed.join(", ")}`);
  }
  protectBackendKeys(envPath, templatePath);
  masker.learn(secretValues(readBackendEnv(envPath, secretCipher)));
  for (const problem of settingProblems(readBackendEnv(envPath, secretCipher))) logLine(`setting ${sentence(problem)}`);
  stepReport("configure", "Configuration ready.", 1);
  return envPath;
}

/** Brings the settings file of an older version up to date. The studio starts either way. */
function upgradeBackendSettings(envPath: string, templatePath: string): void {
  try {
    const { added, removed, environment } = upgradeSettings({
      envPath, templatePath, cipher: secretCipher, version: app.getVersion(),
    });
    if (added.length) logLine(`new settings with their default: ${added.join(", ")}`);
    if (removed.length) logLine(`settings nothing reads any more, taken out: ${removed.join(", ")}`);
    if (environment) logLine("ENVIRONMENT is now desktop");
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    logLine(`could not bring the settings file up to date: ${reason}`);
    void dialog.showMessageBox({
      type: "warning",
      title: "The settings file was not updated",
      message: "theStudio could not add this version's new settings to its settings file. It starts with the file as it was.",
      detail: `Your films, keys and settings are not changed. The app tries again at its next start.\n\nFile: ${envPath}\nReason: ${reason}`,
    });
  }
}

/** Encrypts the keys in backend.env with the Windows account. The studio starts either way. */
export function protectBackendKeys(envPath: string, templatePath: string): void {
  try {
    const result = protectSecrets(envPath, templatePath, secretCipher);
    logLine(`keys in backend.env: ${result}`);
    if (result === "replaced") {
      void dialog.showMessageBox({
        type: "warning",
        title: "Saved keys could not be opened",
        message: "Windows could not open the saved keys. This happens when the app's folder comes from another PC or account.",
        detail: "Your productions are not affected. Enter your AI provider keys again in Settings.",
      });
    }
  } catch (error) {
    logLine(`could not encrypt the keys: ${error instanceof Error ? error.message : String(error)}`);
  }
}
