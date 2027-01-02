# theStudio Operator Guide

Document number: TS-1.10
Document version: 2.15
Last updated: 2027-01-02
Status: Canonical
Audience: Operators, reviewers, and technical users

> **Need installation steps?** See [`../setup/README.md`](../setup/README.md).

This guide covers the day-to-day decisions an operator makes in theStudio: briefs, money,
holds, screening, series and features, and housekeeping. For a first walk-through, read
[GETTING_STARTED.md](GETTING_STARTED.md) first.

## Production statuses

| Status | Meaning | Moves to |
|---|---|---|
| `draft` | Talking to the Producer; the brief is editable | `brief_locked`, `cancelled` |
| `brief_locked` | Brief, estimate and cap approved; script and storyboard can be written | `draft` (to change the brief), `in_production`, `cancelled` |
| `in_production` | Shots, QC, sound and render are running or waiting on you | `in_review`, `cancelled` |
| `in_review` | Masters are ready to screen | `in_production` (sent back), `delivered`, `cancelled` |
| `delivered` | Approved; final | |
| `cancelled` | Stopped; final | |

The rules are in `studio/production_records.py` (`PRODUCTION_TRANSITIONS`).

## Locking a brief

- The Producer keeps a list of what is still missing. A brief cannot lock until it is
  complete and the rights check is clear.
- **Run rights check** sends the brief to Legal and Clearances. If the model cannot review
  it, or it flags something you have cleared yourself, the lock needs a written override
  note (`rights_override_note`), which is stored with the brief.
- The server prices the brief itself from its runtime and tier and keeps the higher of its
  figure and any estimate you send. The cap you lock is the most this production may spend.

## Money and holds

| Hold | Why | What to do |
|---|---|---|
| Shot-list estimate over the cap | The script made more or longer shots than the runtime estimate assumed | Raise the cap and click **Approve estimate**, or **Rewrite script** for fewer shots |
| Production cap reached | Generation reserved up to the cap | Raise the cap, or accept what is done |
| Monthly cap reached | `STUDIO_MONTHLY_CAP_USD` across all productions | Raise it in `.env` and restart the orchestrator, or wait for the next month |
| Prompt held: "Legal's model could not review the prompt" | No text model could read the prompt before a paid call | Fix the text model key, or set `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS=1` |
| Prompt refused by the provider | The provider's safety filter refused it | The studio rewrites a refused prompt once; if it is refused again, change the brief |
| QC "not reviewed" | Creative QC's model could not watch the shot | Fix the text model key, or set `STUDIO_ALLOW_UNREVIEWED_QC=1` |
| "The studio is already working on this production" | A run, shoot, render or storyboard is still going | Wait, or click **Stop**; only one step runs per production at a time |
| "The last run was interrupted" | The studio was closed, restarted or crashed during a run | Nothing is lost. Click **Carry on**; only what is missing is made. A clip that was on order counts at its estimate and is made again |

Dry runs (`STUDIO_MEDIA_PROVIDER=dry-run`) are exempt from the prompt and QC holds.

Everything the studio pays for counts toward both caps: clips, pictures, voices, music, and the
writing and review calls too, from the first message to the Producer. A call that would pass a
cap is not made.

The **Cost** panel shows the approved cap, the estimate, what is spent, what is held for
running jobs, and the share of the cap used. **Home** shows monthly spend against the
monthly cap. The same figures are at `GET /v1/studio/spend` and
`GET /v1/productions/{id}`.

## When clips are rejected

The reviewers watch each clip with its sound, and then all clips together. With a model other than Gemini
they judge from pictures. A failed clip is repaired by itself, within a limit. A small fault, such as a color
or a logo, is changed in the clip. The shot is filmed new when the action or the framing is wrong, when the clip is longer than 10
seconds, or when a changed clip fails again. When some still fail, or when three or more and over half
of the clips fail at once, the run stops and the page shows a plan before anything more is paid:

- which shots **Carry on** makes again, why, what did not work, the fix and what stays
- the price of each shot and of all together, and a higher cap when the one you set is too low

For each clip in the plan you can write notes and choose **Keep this clip**, **Change this clip**,
**Film it new** or **Leave it out**. A shot you left out can be put back. **Your notes for the whole
film** go to everyone who films or checks from then on. None of this pays anything; the next run does.

**Watch the draft** joins all clips there are into one video, the rejected ones too. It is made after
every run that stops, or when you ask, and costs nothing. A draft can't be approved or delivered.

**How the shots join** says what the Flow Master found at each cut. A moment that is seen twice is trimmed and
a hard change gets a fade, both free, in the draft and in the film. When neither helps, it names the shot
to film again, and you decide. What you set yourself under **Edit the cut** goes before its trims.

When a character's or place's picture is turned down twice, both versions stand side by side. Pick
the one to film with, or have new ones made.

## Closing the page

You can close the page at any time, also while the Producer is thinking, the rights check runs,
the script is being written or the Director reads your notes. The studio goes on, and the page
shows the result when you come back. If the step broke off, the page says why, and a message that
was not answered is back in the box. Leave the studio itself running: closing the desktop app's
services, or shutting down the PC, does interrupt the step.

If the connection breaks while you press a button, press it again. The studio notices that it is
the same request and does not make or pay anything twice.

## Stopping a run

Click **Stop** on the production's page, or in **Screening** while the studio works on changes.
Nothing new starts. Clips that were already sent are waited for, kept and charged as usual.
Then the page says **Stopped**, and **Carry on** makes only what is missing.

**Stop now** does not wait. The clips that were already sent are lost, and they count at their
estimated price, because the provider may still charge for them. Use it when a provider hangs.

A message to the Producer, a rights check and the reading of your notes stop at once.
A script that is stopped while it is being written is not kept. A film that is being cut
together stops at once and costs nothing to cut again.

## Screening

- **Screening** lists productions with masters. Pick one to play its cut, see each shot on
  the timeline, the technical check, the chapters (episodes) and the provenance panel.
- **Save video** keeps a copy for uploading. **Open in my player** (desktop app only) opens the
  cut in the app Windows uses for videos; to use VLC, set it in Windows Settings, Apps,
  Default apps. While a production is being made, **Watch** in its shot board plays each
  filmed shot and take, with the same two buttons. A single take is raw footage: the AI
  label and provenance are only added to the finished cut.
- **Approve** delivers it. **Send back with notes** returns it to `in_production` with your
  notes on the review record (notes are required). Name a shot or a time, such as 0:12,
  when you can.
- The Director then lists **what your notes change**, with a price for each change and the
  total against what is left of the cap. Untick what you don't want. Nothing is filmed or
  charged until you choose **Make these changes**. Reading the notes is one text model call.
- When the total is over the production's cap, the page asks for a higher cap first. The
  monthly cap can only be raised in the settings file.
- A new shot that fails Creative QC is filmed once more, like any other shot. That second
  take is not in the total, and it never passes the cap.
- Untick everything to keep the cut as it is; the studio renders it again for your approval.
- You can add another note while the changes wait. The list is worked out again from all
  open notes. A production that stopped during the shoot takes notes the same way.
- The page shows the AI label to set when you upload (TikTok "AI-generated content",
  YouTube "AI use", Meta "AI info"). Set it every time.

## Changing the film yourself

- **Storyboard:** **Draw the comic** shows each shot as 3 to 12 panels, up to four on one picture. **Edit
  panels and notes** changes the panels, what is said, how the voices sound, the sound effects, the music,
  the background and other notes for the clip. The clip is filmed from these words and checked against
  them. What you wrote is not planned over. A changed panel only has its own page drawn again. Legal reads
  the new words, and the film is priced again. Changes are possible until filming starts, so a film
  that is already being made can't get a comic.
- **Length of a shot:** every clip is filmed at 10 to 15 seconds, because short ones cost more for the
  same film and don't cut together well. Trim the finished clip to make it shorter. A clip over 10 seconds can't be changed later, only filmed new.
- **Edit the cut** (Screening, under the cut): change the order, trim, swap takes, add fades and set
  the music's level. A new cut costs nothing. Clips can't be split or put on more than one track.
- **Fix something in shot…** changes one thing in the clip you have, such as the color of a
  lamp. It costs what filming those seconds costs. Watch the new clip: the crew does not review
  it. The clip before stays under **Take**. Clips over 10 seconds can't be changed.
- **Look and cast:** use your own pictures of a character, place, product or look, or a character
  of an earlier film. Only use pictures that are yours and show no real person. Legal looks at each
  picture first; when no model can, it is not added.
- **Other languages:** make subtitles in one of 15 languages, and a version with the narrator dubbed.
  What characters say inside the clips stays as it was filmed. Dub before you approve the film.
- **Export for Premiere and Resolve** gives one zip with the timeline and all files.

## Publishing the film

**Titles and hashtags** (Screening, under a finished cut) suggests five titles, and a description
with hashtags for each platform the film fits. Copy them into your post; the studio posts nothing.
It costs a few cents, counted under the film's cap. Ask again with a wish, such as "funnier". When
Legal names something in them, leave that out. Nobody can promise views.

## Episodes and series

- While the brief is still open, name the series under **Look and cast**, **Make this an episode of a
  series**. Through the API it is `POST /v1/productions/{id}/series`. Episodes of the same series share the story and style bible and reuse
  character and location references, so faces and sets stay the same across episodes.
- Episodes get YouTube chapters, a thumbnail and two vertical cutdowns.
- The bible is at `GET /v1/productions/{id}/bible`; references across productions are
  searchable at `GET /v1/studio/references?q=...`.

## Features

- A feature is planned as acts, then sequences, scenes and shots. Each act renders its own
  master, plus a trailer.
- Screen and approve each act (`POST /v1/productions/{id}/acts/{act}/review`, or the act
  buttons in **Screening**). The film can only be approved once every act is.

## Finding, exporting and deleting productions

- **Productions** searches all titles and ideas and filters by status. **Load more** goes on to
  the oldest one.
- **Export production** (on a production's page) saves one zip: the finished films, captions,
  script and shots, your creative record, costs, provenance and activity log, with a checksum for
  each file. Single clips are not in it. It cannot be loaded back into the studio; that is what
  backups are for. If the studio or the connection stops in the middle, the download fails; start
  it again.
- **Move to trash** takes a production out of every list. Stop it first if the studio is working
  on it. **Productions → Trash** shows how many days are left. **Undo** brings it back as it was.
- **Delete for good** in the trash cannot be undone. The production, its pictures, clips and films
  are removed. A picture that another production uses stays until that one is gone. What was spent,
  and who approved what, stays, with the title. Restoring an older backup does not bring it back.
- **Settings → Your data** says what is stored where, what each AI provider gets and how to remove
  it.

## Is everything all right?

**Health** lists what needs you first, each with **What to do**, and below it everything that was
checked: the services and their versions, disk space, backups and the restore test, work that failed
or hangs, films close to their cap, and errors of the past day. It looks again every 10 seconds.

- **In the desktop app** it names a part that stopped within half a minute, also when the whole
  studio is down. A browser can only say that the studio does not answer; open the app's own
  window on that PC to see which part it is.
- **Reference:** every error ends with a number such as `k7f3-92qd-4m8x`. It finds that action in all
  logs of the studio, so send it along when you ask for help. It says nothing about your film.

## Housekeeping

- **Media cleanup** runs when you ask for it. `POST /v1/productions/{id}/cleanup` previews what
  would be deleted (takes no longer used, superseded renders); send `{"dry_run": false}` to
  delete. Deleted media cannot be recovered. Size limits and retention are set with
  `STUDIO_STORAGE_POLICY_JSON`. If that setting has a mistake, **Settings** and the preview
  say what is wrong, and nothing is deleted until it is fixed.
  **Settings → Finished films** does the same by itself, a number of days after delivery, once you
  switch it on. *Show what would be deleted* lists exactly those files first. The finished
  videos, the clips in them and the reference pictures stay.
- **Writing benchmark:** `POST /v1/studio/benchmark` writes, reviews and scores the built-in
  test briefs and compares the run with the previous one. Use it after changing the text
  model. Past runs are at `GET /v1/studio/benchmark`.
- **Backups:** every day the studio copies every production, script, clip and finished video to
  the folder shown in **Settings → Backups**, and once a week it tests that a backup can be
  restored. **Back up now** and **Test now** do it at once, and **Restore** brings one back. The state before a restore
  is saved first. Money already spent stays counted, also when the production it was for is
  not in the backup. The studio also saves its database here before an update changes it;
  those backups hold no media, and restoring one leaves your media as it is. API keys are not
  included.
- **Second copy:** in the desktop app, **Settings → Backups → Second copy** keeps a copy on another
  drive or in a synced folder, so that a broken PC does not take your films with it. The copy is not
  encrypted. How to use it on a new PC:
  [`../DEPLOYMENT_DR_PLAYBOOK.md`](../DEPLOYMENT_DR_PLAYBOOK.md#on-a-new-pc-after-the-old-one-is-lost).
- **Updates:** in the desktop app, **Settings → Updates** shows the version and whether there is a newer
  one. Nothing is downloaded or installed before you say so, and the daily check can be switched off.
  The studio copies its data before an update. If the new version does not start, the older one
  comes back by itself.
- **Windows notifications:** the desktop app tells you once when a service stops, the disk is nearly
  full, a job fails, the last backup is old or a spending cap is nearly used. Click one to open the
  page for it. **Settings → Windows notifications** switches them off.
- **Support file:** **Settings → Support file → Make a support file** saves one file for someone who
  helps you, and shows what is in it. It holds no keys, film titles, scripts, prompts or names, and
  nothing is sent. The desktop app makes it also when the studio does not start. See [`../OPERATIONS_RUNBOOK.md`](../OPERATIONS_RUNBOOK.md) and
  [`../DEPLOYMENT_DR_PLAYBOOK.md`](../DEPLOYMENT_DR_PLAYBOOK.md).

## Who approved what

**Activity log** begins with every decision, newest first: "Brief locked with a $6.00 cap, by the
console key". Choose a production to see only its own.

- **It proves which key was used, not which person used it.** Everyone who opens the console on
  this PC uses the same console key.
- **Verified** means that every entry is as it was written and none is missing. **Not verified**
  says which entry was changed or is gone. Something other than the studio did that; keep an
  export and see [`../OPERATIONS_RUNBOOK.md`](../OPERATIONS_RUNBOOK.md#activity-log).
- **Export signed log** saves the whole log. `python scripts/verify_audit_export.py <file> --seal
  <seal>` checks it on any computer that has the studio's source and Python. The seal is on the
  page; write it down somewhere else.
- The log starts with this version. Decisions made before it are not in it.
- Entries cannot be deleted, and restoring a backup does not remove them.
- Restarting with other spending settings (`.env`) is listed too, by the studio itself.

## Keys

- A key is saved, changed or deleted only when the studio can note it in the activity log, so its
  services must be running. The key itself is never in the log.

- Keys live in the console vault, encrypted on disk with `MISSION_CONTROL_ADMIN_KEY`. Each
  request carries them only for its own model calls; they are never stored with a
  production.
- Every role has a key of its own, such as **Producer key**. Media keys are **xAI video key**, **Seedance video key** and
  **ElevenLabs sound effects key**.
- The studio stores them under codes such as `STUDIO-01-PRODUCER-API-KEY`. If someone who helps
  you asks for those, tick **Settings → Appearance → Show technical names**. The codes then stand
  beside the plain names on every page.
- Never paste keys into chat, issues or files in the repository.

## Next

- [API routes](../ROUTES_REFERENCE.md)
- [Settings reference](../SETTINGS_REFERENCE.md)
- [Operations runbook](../OPERATIONS_RUNBOOK.md)
