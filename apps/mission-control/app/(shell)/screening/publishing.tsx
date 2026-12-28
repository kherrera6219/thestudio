"use client";

import { useEffect, useId, useRef, useState } from "react";

import { Panel } from "../../components/panel";
import { SystemMessage } from "../../components/status";
import {
  errorWords,
  getStudioProduction,
  suggestStudioPublishing,
  untilIdle,
  type StudioPost,
  type StudioPublishing,
} from "../../lib/api-client";
import { copyToClipboard } from "../../lib/clipboard";
import { formatDateTime } from "../../lib/format";
import { operatorRecoveryMessage } from "../../lib/operator-auth-error";

type Film = Awaited<ReturnType<typeof getStudioProduction>>;

const STEP = "publishing";

/** Titles, descriptions and hashtags for a finished film, to copy into the post. */
export function Publishing({ productionId }: { productionId: string }) {
  const id = useId();
  const [film, setFilm] = useState<Film | null>(null);
  const [wish, setWish] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const alive = useRef(true);
  useEffect(() => {
    let open = true;
    alive.current = true;
    async function load() {
      const loaded = await getStudioProduction(productionId);
      if (!open) return;
      setFilm(loaded);
      // They were asked for before this page was opened.
      if (loaded.running_job?.kind !== STEP) return;
      setBusy(true);
      const done = await untilIdle(productionId, () => open);
      if (!done) return;
      setFilm(done);
      setBusy(false);
    }
    load().catch(() => undefined);
    return () => {
      open = false;
      alive.current = false;
    };
  }, [productionId]);

  if (!film) return null;
  const advice = film.metadata.publishing;

  async function suggest() {
    setBusy(true);
    setError(null);
    try {
      await suggestStudioPublishing(productionId, wish.trim());
      const done = await untilIdle(productionId, () => alive.current);
      if (!done) return;
      setFilm(done);
      if (done.step_problem?.kind === STEP) throw new Error(done.step_problem.error);
      setWish("");
    } catch (cause) {
      setError(operatorRecoveryMessage(errorWords(cause, "The suggestions could not be made.")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel
      title="Titles and hashtags"
      description="The Audience Analyst suggests what to publish this film with. You copy it into the post yourself; nothing is posted for you."
    >
      {advice && <Suggestions advice={advice} />}
      <form
        className="shot-form"
        onSubmit={(event) => {
          event.preventDefault();
          void suggest();
        }}
      >
        {advice && (
          <div className="field">
            <label htmlFor={id}>What should be different? (optional)</label>
            <input
              id={id}
              type="text"
              maxLength={500}
              value={wish}
              disabled={busy}
              placeholder="Funnier, or for parents"
              onChange={(event) => setWish(event.target.value)}
            />
          </div>
        )}
        <div className="inline-actions">
          <button type="submit" className={advice ? "secondary-button" : "primary-button"} disabled={busy}>
            {buttonWords(busy, Boolean(advice))}
          </button>
        </div>
      </form>
      {error && (
        <SystemMessage tone="critical" title="That did not work">
          {error}
        </SystemMessage>
      )}
    </Panel>
  );
}

function buttonWords(busy: boolean, again: boolean): string {
  if (busy) return "Looking at the film and the web, about a minute...";
  return again ? "Suggest new ones (usually a few cents)" : "Suggest titles and hashtags (usually a few cents)";
}

function Suggestions({ advice }: { advice: StudioPublishing }) {
  return (
    <>
      <Legal legal={advice.legal} />
      {advice.audience && <p>{advice.audience}</p>}
      <h3>Titles, the strongest first</h3>
      <ol className="title-ideas">
        {advice.titles.map(({ title, why }) => (
          <li key={title}>
            <div>
              <strong>{title}</strong>
              {why && <p className="muted">{why}</p>}
            </div>
            <CopyButton text={title} what={`the title ${title}`} />
          </li>
        ))}
      </ol>
      {advice.posts.map((post) => (
        <Post key={post.platform} post={post} />
      ))}
      {advice.searches.length > 0 && (
        <>
          <h3>What people type to find a film like this</h3>
          <p>{advice.searches.join(", ")}</p>
        </>
      )}
      <p className="muted">
        Suggested on {formatDateTime(advice.at)}.{" "}
        {advice.sources.length > 0
          ? "The web was searched for this. Trends move fast, so ask again if you publish much later."
          : "No web search was used, so these do not follow what is popular today."}{" "}
        Nobody can promise views.
      </p>
    </>
  );
}

function Legal({ legal }: { legal: StudioPublishing["legal"] }) {
  if (legal.found.length > 0) {
    return (
      <SystemMessage tone="warning" title="Legal would not publish all of this">
        <ul>
          {legal.found.map(({ name, reason }) => (
            <li key={`${name}-${reason}`}>{[name, reason].filter(Boolean).join(": ")}</li>
          ))}
        </ul>
        Leave out what is named here, or ask for new suggestions.
      </SystemMessage>
    );
  }
  return legal.read ? null : (
    <SystemMessage tone="warning" title="Not checked by Legal">
      No model could check these for real people and brands. Read them with that in mind before you publish.
    </SystemMessage>
  );
}

function Post({ post }: { post: StudioPost }) {
  const tags = post.hashtags.join(" ");
  const heading = useId();
  return (
    <section className="post-idea" aria-labelledby={heading}>
      <h3 id={heading}>{post.name}</h3>
      <p className="post-text">{post.description}</p>
      {tags && <p>{tags}</p>}
      <div className="inline-actions">
        <CopyButton
          text={[post.description, tags].filter(Boolean).join("\n\n")}
          what={`the ${post.name} text`}
          label={tags ? "Copy text and hashtags" : "Copy text"}
        />
        {tags && <CopyButton text={tags} what={`the ${post.name} hashtags`} label="Copy hashtags" />}
      </div>
    </section>
  );
}

function CopyButton({ text, what, label = "Copy" }: { text: string; what: string; label?: string }) {
  const [state, setState] = useState<"ready" | "copied" | "failed">("ready");
  const words = { ready: label, copied: "Copied", failed: "Select it and copy by hand" }[state];
  async function copy() {
    setState((await copyToClipboard(text)) ? "copied" : "failed");
    window.setTimeout(() => setState("ready"), 2_000);
  }
  return (
    <button type="button" className="secondary-button" aria-label={`${words}: ${what}`} onClick={() => void copy()}>
      {words}
    </button>
  );
}
