"use client";

import { useState } from "react";

import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import { errorWords, getSettingsCheck, type SettingsCheck } from "../../lib/api-client";
import { serviceName } from "../../lib/names";
import { sentence } from "../../lib/settings-check";
import { useLoadData } from "../../lib/use-load-data";

const PLACES: Record<string, string> = {
  development: "a development copy",
  desktop: "the desktop app on this PC",
  staging: "a staging server",
  production: "a production server",
};

const CONSEQUENCE: Record<string, string> = {
  desktop: "It starts also with a value it can't use.",
  staging: "A service does not start with a value it can't use.",
  production: "A service does not start with a value it can't use.",
};

/** Settings that are not used as they were written, and the temporary switches. */
export function SettingsCheckPanel({ title }: { title: string }) {
  const [check, setCheck] = useState<SettingsCheck | null>(null);
  const [error, setError] = useState<string | null>(null);

  useLoadData(async () => {
    try {
      setCheck(await getSettingsCheck());
      setError(null);
    } catch (reason) {
      setError(errorWords(reason, "No answer from the studio."));
    }
  });

  return (
    <Panel
      title={title}
      description="The studio's settings come from its settings file. Here is what it could not use as written, and what it uses instead."
    >
      {error && <SystemMessage tone="critical" title="The settings could not be checked.">{error}</SystemMessage>}
      {check && (
        <>
          <p className="help-text">
            This is {PLACES[check.environment] ?? check.environment}.{" "}
            {CONSEQUENCE[check.environment] ??
              (check.strict ? CONSEQUENCE.production : "From the next release a service does not start with a value it can't use.")}
          </p>
          {check.problems.length === 0 ? (
            <p>Every setting is used as it is written.</p>
          ) : (
            <ul className="card-list" aria-label="Settings that need a look">
              {check.problems.map((problem) => (
                <li key={problem.name} className="info-card">
                  <p>{sentence(problem)}</p>
                  <p className="help-text">Found by: {problem.services.map(serviceName).join(", ")}</p>
                </li>
              ))}
            </ul>
          )}
          <h3>Temporary switches</h3>
          <p className="help-text">Each one turns off something new, in case it causes trouble. Change it in the settings file.</p>
          <ul className="card-list" aria-label="Temporary switches">
            {check.switches.map((item) => (
              <li key={item.name} className="info-card">
                <h4>{item.on ? "On" : "Off"}</h4>
                <p>{item.purpose}</p>
                <p className="help-text">
                  Its line in the settings file: <code>{item.name}</code>. Normally {item.default ? "on" : "off"}. Goes away after {item.ends}.
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}
