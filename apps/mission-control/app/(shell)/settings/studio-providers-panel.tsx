"use client";

import { useEffect, useState } from "react";

import { Panel } from "../../components/panel";
import { StatusBadge, SystemMessage } from "../../components/status";
import { TechnicalName } from "../../components/technical-name";
import {
  errorWords,
  getStudioProviders,
  getStudioSpend,
  type StudioProviders,
  type StudioSpend,
} from "../../lib/api-client";
import { modelName, providerName } from "../../lib/names";
import { plainName } from "../../lib/producer";
import { usd } from "../../lib/studio";

const RATE_LABELS: Record<string, string> = {
  video_per_second: "Video at 1080p, per second",
  image_per_item: "Image, each",
  voice_per_second: "Voice, per second",
  music_per_item: "Music, each piece",
  music_per_second: "Music, per second",
  xai_video_per_second: "Grok video, per second",
  xai_video_720p_per_second: "Grok video at 720p, per second",
  seedance_per_million_tokens: "Seedance video, per million tokens",
  sfx_per_second: "Sound effects, per second",
};

/** The kinds of media, as the studio's `MediaKind` names them. */
const kindName = (kind: string): string => (kind === "sfx" ? "Sound effects" : plainName(kind));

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
          setError(errorWords(loadError, "Unable to load the media providers."));
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <Panel
      title={title}
      description="Video, image, voice and music models the studio uses. Their keys are the ones under API keys."
    >
      {error && (
        <SystemMessage tone="warning" title="Media providers are unavailable">
          {error}
        </SystemMessage>
      )}
      {providers && <Providers providers={providers} />}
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

function Providers({ providers }: { providers: StudioProviders }) {
  const warnings = providers.model_warnings ?? [];
  const mistakes = providers.storage_policy?.problems ?? [];
  return (
    <>
      <p>
        Provider: <strong>{providerName(providers.provider)}</strong> <TechnicalName code={providers.provider} />{" "}
        <StatusBadge tone={providers.key_in_environment ? "healthy" : "warning"}>
          {providers.key_in_environment ? "Key set on the server" : "Uses the keys above"}
        </StatusBadge>
      </p>
      {warnings.length > 0 && (
        <SystemMessage tone="warning" title="A model setting is out of date">
          {warnings.join(" ")}
        </SystemMessage>
      )}
      {mistakes.length > 0 && (
        <SystemMessage tone="warning" title="The storage settings have a mistake">
          Media cleanup deletes nothing until this is fixed. {mistakes.join(". ")}.
        </SystemMessage>
      )}
      <dl className="card-meta" aria-label="Models">
        {Object.entries(providers.models).map(([kind, model]) => (
          <div key={kind}>
            <dt>{kindName(kind)}</dt>
            <dd>
              {modelName(model)} <TechnicalName code={model} />
            </dd>
          </div>
        ))}
      </dl>
      <dl className="card-meta" aria-label="Estimate rates">
        {Object.entries(providers.rates)
          .filter(([, rate]) => rate > 0)
          .map(([name, rate]) => (
            <div key={name}>
              <dt>{RATE_LABELS[name] ?? plainName(name)}</dt>
              <dd>{rate < 0.01 ? `$${rate.toFixed(3)}` : usd(rate)}</dd>
            </div>
          ))}
      </dl>
      {providers.unconfigured_kinds.length > 0 && (
        <SystemMessage tone="info" title="Not set up yet">
          {providers.unconfigured_kinds.map(kindName).join(", ")}
        </SystemMessage>
      )}
      <Terms terms={providers.terms} />
    </>
  );
}

function Terms({ terms }: { terms: StudioProviders["terms"] }) {
  if (!terms.label) return null;
  return (
    <p className="muted">
      Terms: {terms.label}
      {terms.commercial_use ? `. ${terms.commercial_use}` : ""}
      {terms.checked_on ? ` (checked ${terms.checked_on})` : ""}
      {terms.terms_url && (
        <>
          {" "}
          <a href={terms.terms_url} target="_blank" rel="noreferrer">
            Read the terms
          </a>
        </>
      )}
    </p>
  );
}
