/**
 * The only place in the console's server that reads the environment. Each function reads a
 * setting of shared_runtime/settings_catalog.py when it is called, with its type.
 */
import {
  environmentOf,
  isKnownPassword,
  isServer,
  readFlag,
  readNumber,
  readText,
  sentence,
  settingProblems,
  type SettingName,
  type SettingProblem,
} from "../settings-check";

export const text = (name: SettingName): string => readText(process.env, name);
export const number = (name: SettingName): number => readNumber(process.env, name);
export const flag = (name: SettingName): boolean => readFlag(process.env, name) === true;
/** For a setting whose default depends on something else: null when it is not set. */
export const flagIfSet = (name: SettingName): boolean | null => readFlag(process.env, name);

/** Whether others can reach this console: ENVIRONMENT is staging or production. */
export const runsOnServer = (): boolean => isServer(process.env);

const runsOnDesktop = (): boolean => environmentOf(process.env.ENVIRONMENT) === "desktop";

export const consoleProblems = (): SettingProblem[] => settingProblems(process.env, "console");

/** What would leave a console that others can reach open. */
function weakSettings(): string[] {
  const weak: string[] = [];
  for (const name of ["OPERATOR_SESSION_BYPASS", "MISSION_CONTROL_BYPASS_AUTH"] as const) {
    if (flag(name)) weak.push(`${name} is on, so nobody has to sign in`);
  }
  if (!text("MISSION_CONTROL_ADMIN_KEY")) weak.push("MISSION_CONTROL_ADMIN_KEY is not set");
  for (const name of ["MISSION_CONTROL_ADMIN_KEY", "MISSION_CONTROL_SESSION_SECRET", "VAULT_ADMIN_KEY"] as const) {
    if (isKnownPassword(text(name))) weak.push(`${name} has a value from the public examples`);
  }
  return weak;
}

/**
 * Log what is wrong with the console's settings, once, at the start. Returns the reasons not
 * to start: weak settings on a server, and values it can't use when it is strict.
 */
export function checkAtStart(): string[] {
  const problems = consoleProblems();
  for (const problem of problems) console.warn(`setting ${sentence(problem)}`);
  // Never on the desktop: a bad value must not lock a person out of their films.
  const strict = runsOnServer() || (flag("STUDIO_STRICT_SETTINGS") && !runsOnDesktop());
  return [
    ...(runsOnServer() ? weakSettings() : []),
    ...(strict ? problems.filter((problem) => problem.stops).map(sentence) : []),
  ];
}

export function stopWithBadSettings(): void {
  const reasons = checkAtStart();
  if (reasons.length === 0) return;
  console.error(`The console does not start with these settings:\n- ${reasons.join("\n- ")}`);
  process.exit(1);
}
