"use client";

import { useEffect, useState } from "react";

import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage } from "../../components/status";
import { getStudioProviders, getStudioSpend, type StudioProviders, type StudioSpend } from "../../lib/api-client";
import { usd } from "../../lib/studio";

const RATE_LABELS: Record<string, string> = {
  video_per_second: "Video, per second",
  image_per_item: "Image, each",
  voice_per_second: "Voice, per second",
  music_per_second: "Music, per second",
};

/** Read-only view of the studio's media providers, rates and monthly spend (build-out PR 9). */
export function StudioProvidersPanel({ title }: { title: string }) {
  const [providers, setProviders] = useState<StudioProviders | null>(null);
  const [spend, setSpend] = useState<StudioSpend | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([getStudioProviders(), getStudioSpend().catch(() => null)])
      .then(([info, month]) => {
        if (!cancelled) {
          setProviders(info);
          setSpend(month);
        }
      })
      .catch((loadError: unknown) => {
        if (!cancelled) {
          setError(loadError instanceof Error ? loadError.message : "Unable to load the media providers.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <Panel
      title={title}
      description="Video, image, voice and music models the studio uses. Keys come from the vault above."
    >
      {error && (
        <SystemMessage tone="warning" title="Media providers are unavailable">
          {error}
        </SystemMessage>
      )}
      {providers && (
        <>
          <p>
            Provider: <strong>{providers.provider}</strong>{" "}
            <StatusBadge tone={providers.key_in_environment ? "healthy" : "warning"}>
              {providers.key_in_environment ? "Key set on the server" : "Key comes from the vault"}
            </StatusBadge>
          </p>
          <dl className="card-meta" aria-label="Models">
            {Object.entries(providers.models).map(([kind, model]) => (
              <div key={kind}>
                <dt>{kind}</dt>
                <dd>{model}</dd>
              </div>
            ))}
          </dl>
          <dl className="card-meta" aria-label="Estimate rates">
            {Object.entries(providers.rates).map(([name, rate]) => (
              <div key={name}>
                <dt>{RATE_LABELS[name] ?? name}</dt>
                <dd>{usd(rate)}</dd>
              </div>
            ))}
          </dl>
          {providers.unconfigured_kinds.length > 0 && (
            <SystemMessage tone="info" title="Not set up yet">
              {providers.unconfigured_kinds.join(", ")}
            </SystemMessage>
          )}
          {providers.terms.label && (
            <p className="muted">
              Terms: {providers.terms.label}
              {providers.terms.commercial_use ? `. ${providers.terms.commercial_use}` : ""}
              {providers.terms.checked_on ? ` (checked ${providers.terms.checked_on})` : ""}
              {providers.terms.terms_url && (
                <>
                  {" "}
                  <a href={providers.terms.terms_url} target="_blank" rel="noreferrer">
                    Read the terms
                  </a>
                </>
              )}
            </p>
          )}
        </>
      )}
      {spend && (
        <p>
          This month ({spend.period}): {usd(spend.settled_usd)} spent, {usd(spend.reserved_usd)} held for{" "}
          {spend.open_jobs} running jobs
          {spend.monthly_cap_usd !== null ? `, cap ${usd(spend.monthly_cap_usd)}` : ", no monthly cap"}.
        </p>
      )}
    </Panel>
  );
}
