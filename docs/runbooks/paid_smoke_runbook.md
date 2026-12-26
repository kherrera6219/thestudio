# Paid Smoke Runbook

Document number: TS-5.11
Document version: 2.0
Last updated: 2026-12-26
Status: Canonical
Audience: The owner

The paid smoke makes one real 15-second film with the real AI providers and shows what it
cost. It proves what the free tests can't: that the keys, the models and the prices work.

**It spends real money: $6 at most by the studio's own caps, about $4.66 by its estimate.**
It has not been run yet. Nothing starts it except a person: no push, pull request or timer.

## Once, before the first run

1. In GitHub, open the repository's **Settings → Environments → New environment** and name
   it `paid-smoke`.
2. Tick **Required reviewers**, add yourself, and save. Each run then waits for your
   approval. Do this first: without it, GitHub makes the environment by itself, with no
   approval step. If GitHub doesn't offer **Required reviewers** (some plans leave it out for
   private repositories), the typed confirmation is the only guard.
3. Under **Settings → Secrets and variables → Actions**, check that
   `QUALIFICATION_GEMINI_API_KEY` is set. It pays for pictures, clips, voice and music.
   `QUALIFICATION_LLM_PROVIDER`, `QUALIFICATION_OPENAI_API_KEY` and
   `QUALIFICATION_ANTHROPIC_API_KEY` are optional; without them Gemini also writes and reviews.
4. Set a spending limit on the provider's own billing page too. The studio's caps count
   what it knows; the provider's bill is the final word.

## Run it

1. Open **Actions → Paid Smoke → Run workflow**.
2. Type `SPEND UP TO 6 USD` in the box and press **Run workflow**. Any other words stop the
   run before anything starts.
3. Approve the run when GitHub asks.
4. Wait. Starting the studio and making the film can take up to 90 minutes.

To stop it, press **Cancel workflow**. A job that was already sent to a provider may still
be billed.

## What it does

1. Starts the full stack with the keys and `STUDIO_MONTHLY_CAP_USD=6`.
2. Checks for free that the monthly cap is $6 or less, that the studio uses real providers
   and has a key, and that the film's estimate is not above $6. If one of these is wrong, it
   stops and nothing is spent.
3. Goes through the Producer, the rights review, the lock (cap $6) and the script. It checks
   the new estimate each time and stops before the shoot if it is above $6.
4. Films once. If the studio stops or fails, the smoke stops too: it never starts the film
   again and never raises a cap. Inside the run the studio may film a weak shot again, as it
   always does, within the same caps.
5. Checks the finished film and writes the spend report, also when something failed.

## Read the result

The run's **Summary** page shows the spend report. The `paid-smoke` download, kept for 30
days, has `master.mp4`, `spend-report.md` and `spend-report.json`.

- **Estimates**: before the first call, from the brief, and from the shot list.
- **Actual**: what the studio counted, with work still reserved at its estimate.
- **Items**: each picture, clip, voice line, music cue and effect with its provider, model
  and cost. Text calls are one line, because the studio records them as money only.

Green means that a finished film of about 15 seconds came out for $6 or less. Watch it
yourself: the smoke can't judge whether it is good, and it does not approve or deliver it.

## When it is red

- **"above the $6.00 cap" for an estimate:** prices or the plan changed. Nothing more was
  started. Check the rates in [../SETTINGS_REFERENCE.md](../SETTINGS_REFERENCE.md).
- **"no Gemini key", "no language model answered":** a secret is missing, wrong or expired.
- **"the run stopped before a cut was finished":** the text after it names the step.
- **"the spend could not be read":** look at the provider's billing page.

Read the reason before you run it again. Each run starts a new, empty studio, so the $6 cap
counts from zero: two runs can cost $12. **Re-run jobs** in GitHub is also a new paid run.

## Rehearse for free

With a stack in sample mode, the same script makes a film of test patterns for $0:

```bash
INTERNAL_SERVICE_API_KEY=<the stack's key> python scripts/paid_smoke.py --allow-sample
```
