# Step 05 — First Production

Document number: TS-1.06  
Document version: 2.9  
Last updated: 2026-12-29  
Status: Canonical  
Audience: Operators

With the stack healthy at `http://localhost:3200` (Step 04), this step puts your provider
keys in the vault, runs one production with placeholder media at no cost, and then makes
the first real video under a spend cap.

---

## 1. Get the API keys

Chat subscriptions (Gemini Ultra, ChatGPT Pro, Claude Pro, SuperGrok) do not include API
use. Each provider bills API calls separately, so create API keys with billing turned on:

| Provider | What the studio uses it for | Where to get a key | Needed? |
|---|---|---|---|
| Google Gemini API | Writing and review, Omni video, Nano Banana frames, Gemini TTS voices, Lyria music | Google AI Studio, API keys (billing on the project) | Yes |
| xAI | Grok Imagine, the second video model (long, VFX and animation shots) | xAI console, API keys | Optional |
| BytePlus | Seedance, the third video model (the same shots, without an xAI key) | BytePlus console, ModelArk, API keys | Optional |
| ElevenLabs | Sound effects and ambience under each shot | ElevenLabs, Developers, API keys (starts with `sk_`) | Optional |

Set a monthly budget alert in each provider's console as well. The studio's own caps
only count what the studio spends.

## 2. Put the keys in the vault

Keys go in the console vault, never in chat, tickets or files in the repository. The vault
encrypts them on disk with `MISSION_CONTROL_ADMIN_KEY`, and each request carries them only
for its own model calls; they are never stored with a production.

1. Open **Settings** (`http://localhost:3200/settings`).
2. **Gemini:** choose **Configure** beside any role's key (for example **Producer key**), paste
   the Gemini key, tick **Use this key for all 38 roles**, and save. Every role and the media
   generators use it.
3. **xAI:** paste the key into the **xAI video key** row (optional).
4. **BytePlus:** paste the key into the **Seedance video key** row (optional).
5. **ElevenLabs:** paste the key into the **ElevenLabs sound effects key** row (optional).
6. Click **Test** on each row. A green result means the provider accepted the key.

Without an xAI or BytePlus key every shot stays on Gemini; without the ElevenLabs key the sound pass
skips effects and still makes the score.

## 3. Set the spend limits

In `.env`, before the real run:

```dotenv
# The most the studio may spend in a calendar month, across every production.
STUDIO_MONTHLY_CAP_USD=50
# One model per shot for the first run (no alternate takes to compare).
STUDIO_COMPARE_TAKES=off
```

Restart the orchestrator after changing `.env`:
`docker compose --env-file .env -f deploy/docker-compose.yaml up -d orchestrator`.

Each production also gets its own cap when you lock its brief (section 5). Generation
reserves each job's cost against both caps before it starts, and stops when either is
reached.

## 4. Dry run first (no cost)

A dry run goes through every step with placeholder pictures and sound, so you can check the
whole flow, the render and the screening room without spending anything.

1. In `.env`, set `STUDIO_MEDIA_PROVIDER=dry-run` and restart the orchestrator.
2. Make a production as in section 5. Writing still uses the Gemini key (a few cents);
   media is placeholders.
3. Open the screening room and play the master. Check the length, the captions and the
   provenance panel.
4. Set `STUDIO_MEDIA_PROVIDER=gemini` again and restart the orchestrator.

## 5. The first real production

1. Open the console (`http://localhost:3200`), say what you want to make and click
   **Start with the Producer**.
2. Talk it through: the platform (for example YouTube Shorts or TikTok), the length (65
   seconds to 2 minutes is the first target), the look and the tone. Pick from the
   Producer's suggestions, type your own or click **You decide the rest**, until **Needed
   before we can start** is gone.
3. Click **Run rights check**. Everything must be generated: no real people, no real
   footage, no copyrighted characters, music or logos.
   The Producer offers this and the next step as buttons in the conversation too.
4. Set the production cap and click **Lock brief and cap**. The estimate and a suggested cap are shown next to it.
5. Click **Write script and storyboard**. The **Creative plan** panel shows the Director's
   vision and the Production Designer's look. Read the script and click **Draw the comic** in the
   **Storyboard**: each shot is shown panel by panel, and can be edited or redrawn, and the price follows. Use **Rewrite script** if the whole is not
   right.
6. If the shot-list estimate is over the cap, the production waits: raise the cap and
   click **Approve estimate**, or rewrite for fewer shots.
7. Click **Start filming**. The studio makes the reference images first, and the Art Reviewer
   checks them. If one is turned down twice, the run stops before any video and the page
   asks you to **Make new versions** or to pick a version and **Film with the picked picture**. Then it generates the shots, has them watched by Creative QC, makes redos, looks at every cut, adds the
   sound pass, renders the masters and stops at the screening room. Spend is shown live.
   If clips still fail after their retakes, the run stops and the page shows a plan with its price
   before **Carry on** makes them again. Add notes, or keep, change or leave out single clips. **Watch the draft** shows what there is so far, and
   **How the shots join** what was found at each cut.
8. In **Screening**, read the **Studio notes** from the Director and the Mix Reviewer (advice
   only) and what Legal saw in the finished film, and watch each master. Change the cut yourself under **Edit the cut**, which is free, or
   **Send back with notes**. **Approve** it when it is right.
9. For the post, **Titles and hashtags** suggests titles, descriptions and hashtags for a few cents.
10. Upload by hand and set the platform's AI label shown on the screening page (TikTok
   "AI-generated content", YouTube "AI use", Meta "AI info").

## 6. Optional: signed Content Credentials

The installed app does this by itself. In a development setup, make a local signer and restart the render
worker:

```powershell
python scripts/make_c2pa_cert.py
docker compose --env-file .env -f deploy/docker-compose.yaml up -d render-worker
```

Files signed with the local signer show as valid but from an untrusted signer. See
`deploy/c2pa/README.md` for a publicly trusted certificate.

## 7. If something goes wrong

| Symptom | What to check |
|---|---|
| **Test** fails on a key | The key has API billing on, and was copied whole. |
| The production stops with "cap" | Raise the production cap or `STUDIO_MONTHLY_CAP_USD`. |
| A prompt is refused | The studio rewrites refused prompts once; read the shot's notes and change the brief. |
| No master | `docker compose -f deploy/docker-compose.yaml logs render-worker orchestrator`. |
| Placeholder media in a real run | `STUDIO_MEDIA_PROVIDER` is still `dry-run`. |
| Shots held with "Legal's model could not review the prompt" | A text model key (Gemini, OpenAI or Claude) is missing or failing. Fix it, or set `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS=1` to accept the phrase screen alone. |
| QC stops with "not reviewed" | Creative QC's model could not look at the shot. Fix the text model key, or set `STUDIO_ALLOW_UNREVIEWED_QC=1`. |
| "the studio is already working on this production" | Another step (a run, shoot, render or storyboard) is still going. Wait for it to finish. |

**Next step:** [Step 06 — Windows Desktop Build & Install](06-windows-desktop-build-and-install.md)
