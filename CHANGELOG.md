# Changelog

Document number: TS-0.10
Document version: 2.32
Last updated: 2027-01-02
Status: Canonical

All notable changes to this project are documented in this file.

The format is based on Keep a Changelog and this project follows Semantic Versioning.

## [Unreleased]

### Every clip is filmed at 10 to 15 seconds (2027-01-02)

- **No clip is filmed shorter than 10 seconds any more.** The limit was 5. Each clip brings its own picture, checks and sound, so short ones cost more for the same film, and they don't cut together well. A 15-second film is one clip, a 30-second film two or three.
- The writer is told how many shots fit the film. Lengths it spreads badly are evened out, and a script with too many shots goes back with the number that fits.
- No clips of 10 to 15 seconds add up to 16, 17, 18 or 19 seconds. The Producer makes such a film 15 or 20 seconds, whichever is nearer, and says so.
- The form for a shot takes 10 to 15 seconds. Trimming a finished clip in **Edit the cut** is still free and can go shorter, and trailers are still cut from short pieces of finished clips. Shots of older films keep their lengths.
- When a note asks for a shorter shot and something else in it changes too, the new clip is 10 seconds or more.
- The first estimate of a 15-second film is about $0.45 lower, because it counts one clip instead of two. Other common lengths cost the same.
- A 10-second shot now goes to the video model for its look. The route for long shots starts above 10 seconds; it started above 8, so nearly every shot took it.
- A sample film starts at 30 seconds, with three shots.

### Dependency updates (2027-01-01)

- 18 Dependabot updates in one change: FastAPI 0.168.4 in all five services, cryptography 51.0.1, psycopg 3.3.11, boto3 1.45.8, undici 8.14.1, Vite 8.4.6, SeaweedFS 4.59, PgBouncer 1.26.1 and three GitHub Actions.
- The optional monitoring stack moves to Prometheus 3.17, Grafana 13.4 and Promtail 3.6. **Copy the `prometheus_data` and `grafana_data` volumes first if you want a way back:** the older versions may not open what the new ones save.
- minimatch 11.0.33, glob 15, js-yaml 4.3.3 and tar 8.2.4 close five security alerts, all in tools that build or test the console and are not shipped with the app.
- **Python moves from 3.14 to 3.15**: the service images, CI, lint and type checks. To run the tests or scripts from a checkout, make a new `.venv` with Python 3.15.

### Documentation of the newest changes (2026-12-29)

- The README, the guides, the status page and the diagrams describe the comic, the reviewers who watch the video, the Flow Master, timed sound effects and Legal's look at the finished film, and say that none of these has worked on a paid film yet.
- The privacy policy, **Settings → Your data** and the first setup say that Google gets the clips, drafts and the finished film as video for review, not only frames.
- The desktop smoke test had failed on `main` since the titles and hashtags came to the screening page: its stand-in for the gateway left out a field that the real one always sends. Saving and opening a cut in the app is tested again.

### Sound effects follow the picture (2026-12-29)

- **The Sound Effects agent now watches each finished clip.** A Gemini model gets the video with its sound at eight pictures a second (another model up to 16 pictures without sound), and says what should be heard and when. The place gets one background, and up to four single sounds, such as a throw or a catch, each start at their own second. Before, each shot got one track made from its written description.
- It adds only what the clip lacks. The sound effects written beside the comic panels (`sound_notes`) go before its own choice, and what the music does there (`music_notes`) goes into the order for the score.
- A sound moves with its picture when you or the Flow Master trim the shot, and is left out when its picture is trimmed away or another take plays. The silence that a sound model puts before a hit is skipped, and a background ends with its shot.
- What was found is kept on the shot, so carrying on after a stop watches and buys nothing twice. A clip that can't be watched gets one effect from its description, as before. Shots that have their effect keep it.
- The planning rate `sfx_per_item` is now $0.09 for each shot: about $0.04 to watch the clip and $0.05 for its sounds. The plan to fix rejected clips now counts the sounds of the good shots too.
- Tested with stand-ins for the AI models and with real renders; how well a live model finds the right second is not known yet.

### A Flow Master, and longer scenes (2026-12-29)

- The Continuity Reviewer is now the Flow Master and does its own work. When the script is approved it writes for every shot how it opens and how it ends, so that the next one picks up from there. The video model gets both with its order.
- After the filming it looks at both sides of every cut. A moment that is seen twice is trimmed (up to 1.5 seconds) and a hard change is softened with a fade, both for free and in the draft and the finished film alike. Your own timeline goes before its trims. When no trim helps, it names the shot to film again and you decide; nothing is filmed by itself for this.
- **How the shots join** on the production page says what was found at each cut and what was done.
- Shots are planned at about 10 seconds, up to 15 when one action needs it, and never under 5. They were 2 to 8 seconds. A throw and its catch belong in one shot. You can still make a shot shorter by hand, and older films open as before.
- New short films start at 30 seconds instead of 15 when you name no length; you can still ask for less.
- The estimate follows the longer shots and counts the look at each cut ($0.06). A clip over 10 seconds can only be filmed new, not changed; the shot form says so.

### The film as a comic before it is filmed (2026-12-29)

- **Draw the comic** on the production page shows every scene as comic panels, from how a shot starts to how it ends. The Storyboard Artist, who now works with a text model, decides how many panels a shot needs: about ten for 15 seconds, more when more happens, 12 at most. Up to four panels are on one picture.
- Beside the panels stand the dialogue, how the voices sound, the sound effects, what the music does, what the background and the ground show, and a field for other notes. The studio fills them in first, except the other notes, and **Edit panels and notes** changes them. What you wrote is not planned over. Legal reads new words before they are kept.
- The clip is filmed from these words, in the order of the panels, and Creative QC checks it against them. An effect before its cause is a fault, such as a ball that is beside the catcher before it has flown there. Background and ground are checked strictly where they matter and mildly where they do not.
- A changed panel has only its own page drawn again. A changed description has the panels planned anew.
- The estimate counts the comic pages, so films with shots of 7 seconds and more are priced a few cents higher. A single picture for each shot is no longer drawn from the console; pictures that are there stay, and the API still draws them.
- API: `comic` on `storyboard/generate`; `panels`, `voice_notes`, `sound_notes`, `music_notes`, `setting_notes`, `setting_matters` and `clip_notes` on `edit-shot`.

### Legal reads once and then looks at the film (2026-12-29)

- Legal no longer reads every picture and clip order from the start. What it cleared with the brief, the plan and the script is not read again; only new words are, such as your notes or a reviewer's fix.
- Legal now looks at frames of the finished film for brand logos, real people and known characters, and the screening room says what it saw. Words alone could not show a logo that the video model drew by itself.
- The quality check of each clip looks closely for small brand marks. Clip orders ask for no logos, and for extras that belong to the world of the film.

### The reviewers watch the video and follow what moves (2026-12-29)

- Creative QC, the Mix Reviewer and the Director get the video itself with its sound, eight pictures a second, when their model is Gemini. Before, they saw five still pictures of a clip and twelve of the whole film, so a throw could fall between two of them. Any other agent that asks to watch gets the video too. Films longer than five minutes are still judged by pictures.
- The reviewer of a clip must say what moves, from where to where, and whether a viewer would believe it. A ball that waits in the air until its catcher runs up to it has to be fixed.
- The whole draft is watched after every filming, also when each clip passed by itself. A clip that breaks the movement at a cut then waits for your decision; it is not filmed again by itself.
- The script says from which side a thrown thing comes, and whether a runner is seen from the front or from behind.
- The estimate counts watching the draft ($0.50).

### Fewer clips filmed new, and no surprise at the cap (2026-12-29)

- The quality check asks for a change to the clip first, for example for a logo, hands or somebody in the background. A clip is filmed new only when its action, its framing or a main character is wrong. A finish that is a little off the asked look is a small fault.
- When the reviewers compare notes, what was seen in a clip stays as its own reviewer wrote it.
- No new take is started by itself when the money left under the cap does not cover the new takes, or when most clips failed, also counting those that wait for your decision.
- On the shot board, the reasons for a new take have the full width.

### Longer films offered after a card, and better second pictures (2026-12-28)

- The Producer offers a longer film when the story does not fit, also when the length was picked on a card. Before, only a typed length counted.
- A character or location picture that the Art Reviewer turns down is made again from the picture there is, and the order names every fault, not only one fix. **Make new versions** does the same.
- Storyboard pictures are told what each character and place looks like. A rule of the style guide is no longer cut in the middle, which once put the wrong number on a shirt.
- Small lettering on a place, such as yard numbers, no longer turns its picture down. The notes box says when what you typed is not saved yet.
- Up to three of these pictures are made and reviewed at the same time, and their reviews think for less long.

### Documentation brought up to date (2026-12-28)

- The README shows the app as it is now: editing the storyboard and the cut, own pictures, other languages, titles and hashtags, what each costs and what is not proven yet. It has new screenshots.
- The guides, the status page, the to-do list and the diagrams follow the changes since 2026-12-27.

### New takes that repair the old one, and your word on every clip (2026-12-28)

- **A rejected clip is changed instead of filmed from nothing.** The reviewers look at the clip and write an order: why it fails, what did not work, what works and stays, and the fix. A fault that can be repaired (a color, an object, a detail) is changed in the clip itself. The shot is filmed new when the action, the framing or the bodies are wrong, when the clip is longer than 10 seconds, when the video model does not take the change, or when a changed clip fails again.
- **Shots go on from each other.** Shots that follow each other in one place are filmed in order, and Google's model sees how the one before ended, in place of the empty picture of the location. The quality check sees it too. A film in one place therefore takes longer to shoot. At a cut the sound of a clip runs on for up to 0.3 seconds under the next one, and clips are brought to one level by up to 12 dB instead of 6.
- **Characters are kept apart.** Each picture is tagged at the character's name in the order, with their looks, and the model is told not to mix them. Location pictures show the empty place. A picture that caused a fault stays out of the next take.
- **Notes at every stop.** The production page has a box for notes on the whole film, and for each clip your notes with Keep this clip, Change this clip, Film it new and Leave it out. None of these pays anything; the next run does.
- **You read why before a new take is paid for.** The plan and the shot board show why, what did not work, the fix and what stays. When three or more clips fail, and more than half of them, the studio stops and asks you instead of making them all again.
- **The Producer says when a story does not fit its length** and offers lengths with their prices.
- **The quality check tells faults a viewer would notice from small ones,** hears the clip, sees five pictures instead of three, and is told what the last order asked for, so that it does not fault a clip for following it.
- **Comparing notes costs less.** Gemini thinks briefly for it. An answer that was lost to thinking is asked for once more, with less of it. The page says when the reviewers could not compare.
- **Prices count more of the reviews.** The plan includes watching the draft together, the music and the last reviews; the planning rate `llm_flat` is now 1.6. A short film is planned with shots of three seconds or more, because a shorter clip costs the same.
- A reference picture that nobody could check is looked at again before more shots copy it. The status sheet no longer says "script approved" when the Script Editor did not answer.
- New routes: `POST /v1/productions/{production_id}/film-note` and `POST /v1/productions/{production_id}/shots/{shot_id}/choice`.

### Titles, descriptions and hashtags for a finished film (2026-12-28)

- **The screening room suggests what to publish a finished film with:** five titles, and a description with hashtags for each platform the film fits, within what that platform takes. Copy buttons put them in the post; nothing is posted for you.
- The Audience Analyst reads the brief and the script and searches the web for how people title and look for such videos now (with a Gemini key; the page says when no search was used). Ask again with a wish, such as "funnier".
- Legal reads the suggestions, and the page names what should be left out.
- It runs when you ask, for a few cents under the film's cap. No live model has been asked yet.
- New route: `POST /v1/productions/{production_id}/publishing`.

### A film in your own hands (2026-12-28)

From the comparison with other AI film apps.

- **The storyboard shows pictures, and each shot can be changed before it is filmed:** its description, camera, words and length, or a new picture of it. A change goes through the rights check, and the price follows.
- **The script can be rewritten with your notes,** and says what it changed.
- **A timeline under the finished cut:** change the order, trim, swap takes, add fades, set the music's level. A new cut is free. Clips can't be split or put on more than one track.
- **Export for Premiere and Resolve:** one zip with the timeline (Final Cut Pro 7 XML), every file and the subtitles. Not opened in either program yet.
- **Your own pictures** of a character, place, product or look are followed in every shot. Legal looks at each one first; without that check it is not used. The data hidden in a photo, such as where it was taken, is removed before it is sent.
- **The cast and places of earlier films can be used again,** with their pictures and voices, and films can belong to a series.
- **Ready-made looks and camera moves** to pick from.
- **Fix something in a shot instead of filming it again:** Google's video model changes the clip you have (up to 10 seconds). The clip before stays as a take.
- **A third video model:** Seedance 2.6, with a BytePlus key. It films the shots that would go to Grok Imagine when there is no xAI key.
- **Subtitles in 15 languages, and the narrator dubbed** in a version of its own. What characters say inside the clips stays as it was filmed. Hindi, Korean, Japanese and Chinese come as a subtitle file only.
- The music is lower only while somebody speaks, not under the whole film.
- **Fixed: after a second render the screening room opened the oldest cut** instead of the new one. Cuts now carry the number of their render.
- Clip repair, Seedance and dubbing were tested with stand-ins for the providers; no paid order has been placed.
- New routes: `edit-shot`, `storyboard/generate`, `timeline`, `export/editors`, `own-picture`, `look`, `cast`, `series`, `repair-shot` and `language` under `/v1/productions/{production_id}`, and `GET /v1/studio/looks`.

### A plan to fix rejected clips, and a draft to watch at any time (2026-12-28)

- **When clips are rejected, the page shows a plan before anything is paid:** which shots Carry on films again, what the reviewer found, what the new take is told, the price of each and of all together, and a cap that fits when the one there is does not.
- **You can watch an unfinished film.** The clips there are, rejected ones too, are joined into one draft after every run that stops, or on request. It costs nothing and is no finished film: it can't be approved or delivered.
- **The quality agents check clips side by side, then watch the draft together and compare notes.** Up to four clips are reviewed at once. After that one review looks at the whole draft, with the notes on cut and sound, for what differs between shots, and words the fixes so that the new clips fit each other. This takes two more AI calls in each round with a failed clip.
- **Any agent can watch what was filmed when its job needs it,** such as the Director reading your notes. An agent asks for a shot, the draft or the film; it pays for one more AI call only then.
- **One clip is filmed first.** When nothing is filmed yet and there are three shots or more, the first clip is made alone and its shape is measured before the others are ordered.
- **The first price expects as many shots as a short film really has.** A 15-second film is priced with 7 shots instead of 2. The paid smoke test makes a 12-second film now, so that it stays under its $6 cap.
- **The sound of the clips is brought to one level,** by at most 6 dB, with a very short fade at each cut.
- The page says when nobody checked a reference picture because the Art Reviewer did not answer. While a run goes on, Progress no longer shows what an earlier run said.
- New routes: `POST /v1/productions/{production_id}/draft` and `POST /v1/productions/{production_id}/fix-plan`.

### Updates of an app that has been used (2026-12-28)

- **Fixed: an update of an app that had been used could stop with "exit code 2".** The console's web server kept pages in the program folder, some with paths longer than the 260 characters that the Windows installer can delete, so the old version could not be removed. Found at the first update on a real PC, where no data was lost. The new version keeps these pages in memory, and its installer clears those of the older version first. The uninstaller does the same.
- The installer check on GitHub's Windows machine now updates and uninstalls an app with such files.

### Vertical films are shot vertically (2026-12-28)

- **Fixed: a film for TikTok, Reels or Shorts was filmed in widescreen,** and the edit would have cut a narrow strip out of each picture. The shoot did not recognise the platforms as the Producer writes them. Found in the first real film.
- Clips that were made in the wrong shape are filmed again by **Carry on**, as long as the film was never cut. This costs what new clips cost, within the cap.

### One piece of music for the whole film (2026-12-28)

- **Clips are ordered with natural sound and without music.** Google's video model put its own music into each clip of the first real film. The edit keeps the sound of the clips and lays the film's score over it, so the music would have changed at every cut and clashed with the score.
- The style guide's list of what to avoid was cut off in the orders for clips and pictures. It now goes along whole, and never pushes out the reviewer's fix.

### The quality check names a safety problem before it stops a clip (2026-12-28)

- **Fixed: clips with ordinary faults were stopped as unsafe.** In the first real film all seven clips got 7 out of 10 for safety without any safety problem being named, so none got its automatic retake and the film waited for a person. The reviewer now has to name each safety problem. A named one, a score below 6, or a low score without an answer to that question still goes to a person.

### The next step is always in sight (2026-12-28)

Found while a first real film was being made.

- **The Producer shows a button for the next step** when the brief is complete: first the check for real people, brands and copyrighted work, then locking the brief with a spend cap. Before, those buttons were only at the bottom of the Brief panel.
- **While the script is written, a bar shows about how far it is**, which agent is working on what, and what the others have finished, with the time each took. The list goes on during the shoot. It was one unchanging sentence for up to several minutes. The percentage is an estimate from the usual length of each AI call; it never goes back, and it slows down when the editor asks for a rewrite.
- **Every step says how long it has run and how long it usually takes**, from the first message to the final cut, and the shoot has a percentage too. The usual times come from the first real film.
- **When a picture was turned down twice, both versions are shown side by side and either one can be filmed with.** The second is not always the better one: in the first film it was the first picture that had the helmet on the ant's head. Before, only the last could be used.
- **Fixed: no clip could be made with Google's video model.** Google refuses a video order that asks it not to store the request. Video requests are now stored at Google and deleted as soon as the clip is here ([PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md)). Pictures, voices and music are still not stored.
- **When the video service accepts no order at all, the shoot ends after the first ones and the page says why.** Before, each shot was tried twice, each try paid for a rights check, and the page offered **Carry on** as if that would help.
- The page says so when the Script Editor did not answer and only the rules were checked. A Gemini call now gets 5 minutes instead of 3: real plans and reviews took up to 2 min 39 s, and two reviews were cut off.
- A line under **Brief, Script, Shoot, Screen, Delivered** says how to reach the next stage.
- **Make it** is now called **Start filming**, and the Producer says that this is when most of the money is spent.
- The lock button stays off until the rights check has run and a cap is filled in, and says so.
- Fixed: after a change to the brief, the page still showed the old rights check as "Clear", and locking was refused.
- Fixed: the desktop app tested its port on another address than the one it listens on.
- Fixed: the studio set aside too little for an AI writing call before it made one, so a long answer could take a film a little over its cap. The first real plan cost $0.34 with $0.17 set aside. It now sets aside about twice that.
- An installed app without the optional tracing service no longer logs a warning about it.

### Proof with every release (2026-12-27)

- **Each release says what proves it:** `release-evidence-<version>.json` names, for each control, the checks that passed in that very run, and the fingerprint of every file and image. A missing or failed check stops the release. It replaces evidence that was written about theFactory.
- New page [OUTSIDE_PROOF.md](docs/OUTSIDE_PROOF.md): what only a real PC, a paid film or another person can show, how to do it, and a record of the results.
- The production overlay says plainly that a studio for several people is not supported yet.

### Tidier code behind the studio (2026-12-26)

Nothing changes on the screens, in the API or in saved data.

- **What was left of the old software pipeline is gone:** its models, topics, senders, wave planner, audit files in object storage, and eleven settings that nothing read. An installed app takes those out of its settings file by itself. Names that hold your data stay, and a test lists each with its reason.
- **Fewer packages:** LangGraph and what came with it are out of the orchestrator, `defusedxml` too, and `jsonschema` is out of the gateway.
- **Rules that CI keeps:** no function with more than 15 decisions, no source file over 600 lines without a stated reason, types on every function, and layers that import only downwards. The largest modules are split along their parts.
- A backup made by version 2.4.0 is restored in a test, and work goes on in it.
- Fixed: with tracing switched on, the dashboard and the message bus never sent a trace, because a package was missing. Both are off in the installed app.
- Fixed: the audit step in CI failed, because it still asked for nine settings that were removed earlier.
- The reliability report calls its numbers `request_*` instead of `mission_*`; older reports are still accepted.

### A console in plain names that works without a mouse (2026-12-26)

- **No codes on the screen.** Settings say "Producer key" instead of `STUDIO-01-PRODUCER-API-KEY`, and roles, services, models, stores, message lanes and states have plain names on every page. For support, **Settings → Appearance → Show technical names** shows the codes beside them. What is stored and sent has not changed.
- **A film from idea to delivery with the keyboard alone**, tested. Every page, dialog, error screen and empty state, and the first and starting windows of the desktop app, are checked with axe.
- Fixed for people who use a keyboard or a screen reader: the command palette let the focus out and lost it when it closed, and its list was not built as one; the key form took no focus and gave none back; dozens of state labels were announced on every change; error pages had no main area; the starting window's progress bar had no name; the alerts and the header did not fit a window of 320 px.
- Fixed: Space on a button of the Protocol bus page paused the live messages instead of pressing the button.
- Fixed: the support file left out the reference numbers that the screens show, such as `k7f3-92qd-4m8x`.
- Fixed: Settings said that the keys load by themselves once the studio runs. They need **Refresh**, and it says so now.
- Under the hood: the large files of the console and the desktop app are split, with the same styles, settings and stored keys; a key vault of an older version opens as before, tested with files that version wrote. No function is over complexity 15, and ESLint enforces it.
- Removed: unused packages (`react-syntax-highlighter`, `ts-node`, `patch-package`; 48 with what they brought) and unused code, also three requests that a page could send to the desktop app and none did.

### A faster studio that rests when you do (2026-12-26)

- **Fast with 1,000 films.** With 20 people at once, 95% of the pages' requests now answer in about 0.1 s; it was 1.3 s. The status sheet of a long film in a large library failed; it takes a tenth of a second now (migration V030 adds the missing indexes).
- **An idle studio asks its database 95% less**, 88% less with the console open. A running film shows as quickly as before.
- **Connections are used again** between the services and to the AI providers, instead of a new one for each request. When a connection that was kept turns out to be closed, a request that could cost money is not sent a second time by itself.
- **Fewer containers.** Jaeger (tracing) and the old status page run only when `COMPOSE_PROFILES` in the settings names them (`tracing`, `dashboard`). An update removes both from an installed studio; no data of yours is in them. Without Jaeger, traces are dropped without errors in the log. Servers that use Jaeger must set `COMPOSE_PROFILES=tracing`.
- **A speed test on every change**, and with 60 people every night: on a calm studio, during a shoot, and without the render worker or Redis. It fails when an answer is an error, misses its target or is clearly slower than before.
- theFactory's documents and evidence are no longer in the tree. `docs/DOCUMENTATION_INDEX.md` says where to find them in git history.
- Fixed: the production audit in CI failed because it looked for theFactory's settings. It now checks what the services need to start, and every failed check stops CI.

### See what is wrong, and find it again (2026-12-26)

- **New page: Health.** It names in plain words what is wrong with the services, their versions, the disk, backups and the restore test, stuck or failed work, spending near a cap, and recent errors, each with what to do. In the desktop app it asks Docker itself, so a part that stopped is named within 30 seconds, also when the whole studio is down. A browser says plainly what it cannot know.
- **One reference number per action**, such as `k7f3-92qd-4m8x`. It goes from the console through every service into the job and the render, is on every log line, and is shown with every error. A job keeps it, also over a restart (migration V029).
- API: `GET /v1/operations/health`. Runs that broke off, and backups, name their `request_id`.
- **Trace headers go only to the studio's own services**, never to an AI provider. A test looks at what every provider client sends. Calls to the render worker and the message bus are traced now.
- **Alertmanager does not start without a real address** in `PAGER_WEBHOOK_URL` and says why in its log. Before, alerts went to a placeholder and nobody was told. It is part of the optional monitoring; the installed app does not use it. Milder alerts are sent too now, twice a day.
- The render worker writes its log like the other services (`LOG_LEVEL`, `LOG_FORMAT`), and the web servers' own lines have the same form.
- Fixed: the window buttons of the desktop app were outside every landmark, so a screen reader could miss them.

### A desktop app that looks after itself (2026-12-26)

- **Windows notifications** for a stopped service, a nearly full disk, a failed job, an old backup and a spending cap that is nearly used. Each is told once, also over a restart, and never while the studio starts, stops or updates. A click opens the right page. **Settings → Windows notifications** switches them off.
- **Settings → Support file** saves one file for someone who helps, shows what is in it and sends nothing. It holds no keys, titles, scripts, prompts, names or addresses, and works when the studio does not start. It replaces the two diagnostics buttons.
- **The app's logs have a limit:** under 50 MB together, also with the endless log of an older version. What the console's own server prints is now kept too. Keys, passwords, email addresses and the Windows user name are masked before writing. Containers keep 30 MB of logs each instead of 500 MB.
- **The certificates of the database and the queue renew by themselves** 60 days before they end, with the old ones in use until the new ones work. Before, the studio would have stopped working 825 days after its installation.
- Fixed: *New Production* and *Screening* in the tray menu opened the window but not the page.
- Fixed: the app did not tell Windows its name, without which Windows does not show an installed app's notifications.
- Fixed: the support report of `POST /v1/maintenance/diagnostics` held values that a person typed, such as a folder with the Windows user name.

### Updates that can go back (2026-12-26)

- **An update that does not start undoes itself.** The app copies the settings, images and database first. If the new services don't become healthy, the older version runs again with its data, and no spending, activity or production is lost. A power cut or a full disk half way is handled too.
- **A release runs exactly the images it was tested with**, by fingerprint (sha256), also PostgreSQL, Redis and the others. An older or changed image under the same tag is no longer used. An app built from source works as before and says what it is.
- **The app tells when there is a new version**, and asks before it downloads and before it installs. It installs only what carries the owner's signature; until the owner has made that key it links to the release page. The check sends nothing about you and can be switched off in **Settings → Updates**.
- **Release candidates** (`v2.5.0-rc.1`) replace nothing: not the newest release, not `latest`, not what the app offers. Publishing is now the last step of a release, after the installer was installed, started, updated and uninstalled on Windows.
- **Images hold only what they need.** Build output, tests, backups and secrets stay out, the build cache is gone from the console's image, and CI refuses an image that grew too large.
- Uninstalling without a window can remove the data: `/S /REMOVEDATA`, and `/REMOVEBACKUPS` for the backups. `/S` alone keeps everything, as before.
- Fixed: an uninstall left a copy of the installer, some 250 MB, on the PC.
- Changed: when you build the app yourself, install over the older version and don't uninstall first.

### Errors that say what to do, and an API that is described (2026-12-26)

- **Every error has one format**: a stable code, a plain message, a next step and the request id, beside the `detail` of before. The codes are listed in `docs/ERROR_CODES.md`.
- **The console shows the next step** with what went wrong, on every page.
- **Every answer of the API is described**, also in Swagger. An answer that does not fit is served as before and noted in the log, so older productions keep opening.
- **CI stops a change that would break programs that use the API**, unless it is recorded with a reason. How old ways are retired is written in `docs/api/README.md`.
- Fixed: a missing key of an AI provider was shown as *Mission Control is not authorized to read live runtime data*. It now says which key to add.
- Fixed: Crew and Databases always said that the message bus listener was not running. Nothing has reported that since the software pipeline was removed, so the line is gone.
- Fixed: downloads and exports did not carry the request id to the orchestrator's log.
- Fixed: a wrong byte range got an answer in plain text without a format.

### Close the page, nothing is lost; press twice, nothing is paid twice (2026-12-26)

- **Slow steps go on when you close the page:** a message to the Producer, the rights check, the script and the reading of your notes. Reload, look at another page or open a second window: the page shows what runs, then the result. If it broke off, the page says why when you come back, and your words are back in the box. **Stop** works on all of them.
- **The same request twice does the work once.** The studio remembers an `Idempotency-Key` for 24 hours (migration V028) and gives the first answer again, with `Idempotency-Replayed: true`. A key that comes back with other content is refused with 422. While the first request still runs, the second gets its answer or a 409 with `Retry-After`. When the studio stopped after money may have been spent, the request is never repeated by itself.
- **The console sends a key for each action** and keeps it until the answer is known, so trying again after a lost connection makes one production, not two.
- API: `Prefer: respond-async` on the Producer, rights review, script, storyboard, single generation, change plan and benchmark answers 202 at once. Without it nothing changes. New: `step_problem`, `running_job.asked` and `POST /v1/studio/benchmark/stop`. One Producer message or rights check runs at a time per production, and no backup or restore runs during a benchmark.
- Fixed: `Idempotency-Key` was accepted and ignored.
- Fixed: two Producer messages at the same moment could lose one of them.

### Settings that say what is wrong with them (2026-12-26)

- **Every setting is defined once**, with its default, range and meaning, and the reference is made from that. All services, the console and the desktop app read their settings through it.
- **A value that can't be used is told**: name, value (never a secret's) and what is used instead, in the logs and in the new **Settings → Settings check**. A misspelled `STUDIO_…` name gets a "did you mean". Staging and production don't start with such a value; from the next release development doesn't either (`STUDIO_STRICT_SETTINGS`). The desktop app always starts.
- **Four environments: `development`, `desktop`, `staging`, `production`**, and every service hears which one it is in. Staging and production refuse weak login settings, missing or well-known secrets and sample mode. The installed app is `desktop`, also after an update.
- **An update brings the installed settings file up to date**: new settings are added, retired ones go, passwords and your own changes stay, and the old files are kept beside it.
- **Temporary switches have an owner and an end date**; the tests fail when one is overdue.
- Fixed: several settings in `.env.example` had no effect in Docker, because Compose did not pass them on, among them `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS`, `GEMINI_GROUNDING_ENABLED` and `PROMPT_GUARD_BLOCK_ENABLED`.
- Fixed: `on` or `yes` counted as off for some settings.
- Fixed: the staging overlay did not tell the services that they were in staging, and left the console unlocked.
- Fixed: the desktop app's own console ignored `STUDIO_MAX_REQUEST_BYTES`.
- Removed settings that nothing reads, among them `GEMINI_THINKING_BUDGET` and the `*_PORT` names without `HOST`.

### Find, export and delete productions; where your data goes (2026-12-26)

- **Search and filter all productions**, and load them page by page. Home, Productions, Screening, the search box and the activity log only knew the newest 50; Home counted those as all. Lists send short entries.
- **Trash.** A deleted production leaves every list and can be brought back for 30 days (`STUDIO_TRASH_DAYS`), or deleted for good. It cannot be deleted while the studio works on it. Migration V026.
- **Deleting for good removes its files too**, except those another production uses. The spend record and the activity log stay. A stop half way is harmless, and restoring an older backup does not bring it back.
- **Export production** saves the films, captions, script, creative record, provenance, costs and log as one zip with checksums, at any size.
- **Settings → Your data** says what is stored where, what each AI provider gets and how to remove it. The setup wizard shows the short form, and a test compares it with the providers in the code.
- Fixed: the button to delete old event records asked for a route the gateway did not have.
- Fixed: a download that broke off in the middle ended as if it were complete.
- Fixed: counts, alerts and crew activity stopped at 200 productions.

### Backups that make and test themselves (2026-12-26)

- **A backup every day, by itself.** A day missed because the PC was off is made up shortly after the next start, never while a film is being made. Seven daily and four weekly backups are kept; those you make yourself stay until you delete them. Failures are shown in Settings and tried again (V027, `STUDIO_UPKEEP`).
- **Media is backed up once.** Backups share one pool of media files, so the second backup adds only what is new. Older backups still restore. The first backup after this update copies all media once.
- **Every week a restore is tested** in a database of its own, and Settings says *Restore tested on …* or what is wrong.
- **A second copy on another drive** (desktop app): choose a USB drive, a network folder or a synced folder. Each file is checked after copying. After 7 days without one the app says so. On a new PC the backups can be brought back from there, without any key from the old one.
- **Uninstalling keeps your backups**, even with *Remove my data*, unless you tick a box of its own. Before, *Remove everything* deleted them as well.
- **Finished films can be cleaned up by themselves**, a chosen number of days after delivery. This is off until you switch it on, and Settings lists exactly what would be deleted.
- Settings shows the last backup and its age, the last restore test, the second copy and the next run.
- A backup now stops when the studio is stopped instead of holding up the shutdown, and checks for free space before it begins.

### Smaller target: limits, fewer secrets, fewer open ports, checked images (2026-12-26)

- **Requests over 2 MB are refused** with a 413 and a plain message, before they are read into memory, in the gateway, orchestrator, protocol bus, render worker and the console's proxy (`STUDIO_MAX_REQUEST_BYTES`). The orchestrator's shot-plan route takes 8 MB (`STUDIO_MAX_SHOT_PLAN_BYTES`): a 10-hour film's plan is about 3.4 MB.
- **The gateway no longer gets the AI provider keys.** It never used them. Every container now has a reviewed list of the secrets it may hold.
- **Only the console (3200) and the gateway (8200) are open** in the installed app and in production. `make up` still opens the databases and internal services, through the new `deploy/docker-compose.ports.yaml`.
- **Every image is pinned** to an exact version and digest, PostgreSQL still on 16. A check in CI refuses an unpinned one.
- **Image scans block** a build and a release on a HIGH or CRITICAL finding that has a fix, now for the console too. CodeQL scans the code, and an OWASP ZAP scan attacks the running API every night.
- **Every route is tested with every kind of key.** A new route fails until someone writes down who may use it.
- Fixed: a role's own service key could start a backup or a restore, read diagnostics and delete audit rows in the orchestrator. The first three now take the gateway's key or an admin, the last an admin only.
- Fixed: the log store of the optional monitoring stack (Loki) was open to the whole network.
- Fixed: text with a character that can't be saved (a zero byte, half of a surrogate pair) answered 500; it is now a 400 that says so.
- Fixed: the setup guide's script gave the operator key and the internal key one value, which made the orchestrator refuse the gateway.
- Removed the unused settings `APPROVAL_TTL_SECONDS` and `ORCHESTRATOR_INTERNAL_BASE_URL`.

### No default passwords, and a limited database account (2026-12-26)

- **The running studio can no longer change its own history.** It works in the database as a limited account, `studio_app`: no changes to the schema, no changing or deleting of audit rows, no deleting of spending. Only migrations, backup, restore and audit retention use the owner's account, and PgBouncer no longer knows that one. An installed studio gets the account by itself at the first start of this version; its data stays as it is.
- **The services do not start with a default or well-known password outside development**, and say which settings to change.
- **An existing database takes over a new password.** The one in the settings is put into the database each time its container starts. Before, changing `POSTGRES_PASSWORD`, or reinstalling the app without its settings, locked the studio out of its data. A stop half way is harmless.
- **Desktop app: a password that a later version added is now made for older installations too.** They used the public default for it. The settings file is written in one step, so a power cut can't leave half of it.
- `make up` and `start_app.bat` add missing service passwords to `.env`. `rotate_secrets.sh` also changes the object store's and render worker's, and says to make the containers again: a restart keeps the old values.
- Fixed: retention's database function could be called by anyone in the database, for any number of days, and could be made to look at a caller's own tables.
- Fixed: the production overlay left the gateway in development mode.

### Who approved what, in a log that shows tampering (2026-12-26)

- **Activity log → Who approved what** lists every decision in plain words with the key it was made with: brief locked and its cap, cap raised, work started, stopped or carried on, rights review overruled, changes agreed, film approved or sent back, clean-ups, backups, restores, changed keys and changed spending settings. It can be filtered by production.
- **It proves which key was used, not which person.** On one PC everyone who can open the console uses the same console key.
- **The log only grows** (table `studio_audit`, migration V025). Each entry carries the hash of the one before it, the database refuses changes, and the end is sealed with a secret that is not in the database. The page checks this each time and says **Verified** or what is wrong, also when the newest entries were cut off.
- **A decision without its entry does not happen**: both are saved together. A provider key is changed only after the change was noted, so the services must run to save one.
- **Export signed log** saves a file that `scripts/verify_audit_export.py` checks on any computer. One changed character fails.
- **Restoring a backup does not erase the log.** It goes on, with an entry that says what was restored. Entries of a backup from another PC are added, whole.
- **Names sent with a request no longer count.** Fields such as `reviewer` and `locked_by` are still accepted and ignored; the key is recorded instead of "operator". The gateway tells the orchestrator whose request it is, and drops such headers when a client sends them.
- Fixed: a request log line said only "audit", and nothing at all with `LOG_LEVEL=WARNING`. Every request, also a refused one, now has one line with its time, id, route, status, duration, key and a keyed hash of the address, in both formats and at every level. Requests refused by the rate limit were missing from the log and the metrics. `AUDIT_LOG_ENABLED`, which nothing read, is gone.
- Fixed: `delivered` could be stored without the approving review's own call. Metrics no longer use unknown paths as labels.
- `APPROVAL_HMAC_SECRET`, which was unused, now seals the log. It goes to the orchestrator and no longer to the console. The installer already made it; nothing to set up.
- New: `GET /v1/audit`, `/v1/audit/verify`, `/v1/audit/export` and `POST /v1/audit/key-changes`.

### A Stop button, and renders that can be stopped (2026-12-26)

- **Stop on the production's page** (and in Screening while changes are made) ends a run in any phase. Nothing new starts, clips that were already sent are waited for and kept, and **Carry on** makes only what is missing.
- **Stop now** does not wait. The clips already sent are lost and count at their estimated price; the page says so before and after.
- It works for the script, the storyboard and changes too, and for a run held by another process, which looks every 2 seconds (migration V023). New route `POST /v1/productions/{id}/stop`; a production now also shows `stopped_run`.
- **One render at a time.** Others wait their turn (`RENDER_QUEUE`, 4) and used to compete for the same memory. FFmpeg now ends, and its files are removed, when a render is stopped, when the studio closes or when the connection drops; before, it kept running.
- `RENDER_TIMEOUT_SECONDS` is now the limit for a whole render, and the orchestrator waits that long; it used to give up after a fixed 1,900 seconds.
- Fixed: when one of several parallel calls failed, the others went on, and could be charged, after the run had ended.
- Fixed: a character or location picture that was still waiting for its review or its redo when a run broke off was used as if it had passed.

### A film every night on the full stack, and a bounded paid test (2026-12-26)

- **Every night CI makes whole films on the real containers, for free.** One goes from idea to delivery through the gateway. One survives a crash of the orchestrator in the middle of the shoot: everything already made is kept and nothing is made twice. One is made, watched and approved in the real console, with nothing mocked.
- **A paid smoke test is ready, and has not been run.** `paid-smoke.yml` makes one real 15-second film for $6 at most. Only a person can start it, by typing a confirmation. It refuses before the first paid call when the estimate is above the cap, never makes a failed film again, and always writes a spend report. Steps for the owner: `docs/runbooks/paid_smoke_runbook.md`.

### The studio notices an outage and recovers by itself (2026-12-26)

- **`/readyz` tells the truth.** Once ready, it said so for good, even with the database or Redis stopped. Both are now asked every 2 seconds, and the gateway's `/readyz` includes the database. In tests it changed to 503 within 4 seconds and back within 4 seconds of the return.
- **Requests get a clear answer during an outage**: 503 with `Retry-After` and "try again shortly", at once instead of an error after 30 seconds. The gateway passes on a 503 with its reason; it used to become a 502.
- **The first requests after an outage work.** Database connections are checked before use, dead ones are replaced, and PgBouncer tries again every 2 seconds instead of 15.
- **Nothing is written twice.** A change that was cut off says that it may not have been saved.
- **The tray says *Studio reconnecting…*** instead of *Studio stopped* while the database is away, and the app asks before it replaces waiting services from another build.
- The gateway's and the dashboard's own image health checks no longer depend on the database or Redis.
- New alert `StudioDependencyDown`; health checks no longer count in the 5xx alerts.

### Retries wait as long as the provider asks (2026-12-26)

- **A shot that failed waits before it is filmed again**: a short random pause, plus the time the provider asks for. If that is over two minutes, the shot goes to another model or is left for later.
- **Model calls pause for a random time** between tries, understand `Retry-After` as seconds or as a date (and Google's own form), and stop at once, saying so in the log, when the provider asks for more than the 2 minutes for retries (`LLM_RETRY_BUDGET_SECONDS`).

### A run survives a restart (2026-12-26)

- **Running work is recorded in the database** (table `studio_jobs`, migration V022), no longer in the memory of one process. One job per production, and one backup or restore for the whole studio, holds across processes too.
- **An interrupted run is found and closed by itself**, within about 75 seconds of a crash and at once after a normal stop. The production page says **The last run was interrupted**, during which step and why, and **Carry on** films only what is missing. Paid work never restarts by itself.
- **Money of an interrupted run is closed right away.** A media order that was never sent is released; one that was sent, or may have been, counts at its reserved amount. A long job's reservations are no longer closed because of their age while it runs.
- **A process that lost its job cannot start new paid work.** A short database outage does not stop a healthy shoot.
- **Stopping the studio is orderly.** New work is refused, running work gets 45 seconds to end (`STUDIO_SHUTDOWN_GRACE_SECONDS`), and then it is stopped and recorded as interrupted.
- After a restore no job from the backup counts as running.
- Large files and backups have their own worker threads, so a long copy no longer holds up the pages.

### The console's pages and the desktop app are tested (2026-12-26)

Tests now cover every page and the desktop app's start-up. They found these faults, now fixed:

- **Desktop app: the status window's Open logs and Hide buttons did nothing during a start or first download**, when they are needed. They work from the beginning now.
- **Desktop app: opening the console from the tray, or starting the app again, during a start opened a console that had no settings, and a second one later.** It now shows the status window until the studio is ready.
- **The cost cap for a change filled itself in again when emptied**, so typing 12 could give 1112. The production page's cap could change while it was being edited.
- **A backup or restore that was refused looked as if nothing had happened.** The reason now stays on the page.
- A failed key save no longer also says that the saved keys could not be read, and *Apply this key to all role slots* no longer stays ticked for the next key.
- **Open Settings** is offered again when the studio refuses the app's sign-in.
- CSV exports open correctly in spreadsheets when a value contains quotes.
- Confirmation windows say **Cancel** (not *Keep Running*), and Tab stays inside them.
- The guided tour can be opened again, its **Next** and **Back** work with Enter, and closing it returns to where you were.
- Removed a Gemini warning in Settings that could never appear.
- CI now measures all console and desktop code: at least 90% of statements, lines and functions, and 85% of branches.

### Tests that guard the API and themselves (2026-12-26)

- **The API's answers are now a checked contract.** `tests/contracts/` stores the shape of what each of the gateway's 45 operations answers, refusals and older productions included. Removing or retyping a field fails the tests; adding one does not.
- **CI fails when a test skips for an unlisted reason**, and names it.
- The backend coverage floor is 90% (was 80%).
- The PowerShell backup and restore drill scripts are tested on Windows in CI.

### A free sample film, from idea to finished file (2026-12-26)

- **Sample mode makes a whole film without a key and for $0.** With `STUDIO_MEDIA_PROVIDER=sample` and `RENDER_SAMPLE_CLIPS=1`, an idea goes through the Producer, the rights review, the script, the shoot, quality control and the render to a real file with picture, sound and captions. The pictures are test patterns and the text roles give scripted answers.
- **A sample film can't pass for a real one.** SAMPLE is burned into every shot, the production page says so, sample and real work never mix in one production, and a sample film can't be approved or delivered.
- Tests now take an idea to a delivered film with the real routes, database, render worker and FFmpeg, including a redo, a refused brief, a reached monthly cap, a screening note and a render worker that is down.

### The spending caps hold when jobs start together (2026-12-26)

- **Jobs that start at the same moment can no longer pass a cap together.** The lock around the caps was let go too early: in a test, eight $1 jobs passed a $1 cap in 19 of 20 tries. Each database step is now one whole transaction, and a job's settlement and its charge are saved together or not at all.
- Tests use the app's own database pool, and a nightly run tries 10,000 reservations.

### Safe updates and lasting spend records (2026-12-26)

- **An update saves your data first.** Before a new version changes the database of an existing studio, it makes a backup of the database (*saved before an update* in **Settings → Backups**). If that can't be saved, the update stops and nothing is changed.
- **A failed update leaves nothing half done.** Each migration and its version record are saved together or not at all.
- **An older version refuses data made by a newer one**, and says to install the newer version. It used to open it and write to it.
- **Money spent stays counted.** Restoring a backup used to forget everything spent since, which reopened the monthly cap. That spending is now kept, in the month and in the productions' totals. Deleting a production keeps its spending too, with the production's id and title.
- Database migration V020: `production_ref` and `production_title` on the spend record.

### Spending counts from the moment a job is sent (2026-12-26)

- **A paid job that is cancelled or lost after it was sent now counts at its estimate.** It used to be released as if nothing was spent. Only a job that was never sent, or that the provider clearly turned down (a refusal, a 4xx, a rate limit), is free. A server error (5xx), or a video job that xAI reports as failed without a price, counts too.
- **A video xAI made and then withheld counts at its price**, also when a rewritten prompt gives a usable one.
- **Writing and review calls that time out, lose the connection or are cancelled after they were sent count at their estimate**, each attempt on its own. Failed connections and error answers stay free.
- A cancelled job finishes writing its spend record before it stops.
- Database migration V021: a spend record says when the job was sent, to which provider and under which id.

### Closing the gates (2026-12-26)

- **A production can only be delivered by approving its cut.** The internal edit route accepted `delivered` and any metadata, so it could skip the approval checks or rewrite reviews, holds and approvals. It now answers 409 for those, for `in_review`, and for masters or checked files added by hand.
- **A mistake in `STUDIO_STORAGE_POLICY_JSON` stops media cleanup.** A typo used to fall back to the 14-day default without a word, and the cleanup then deleted. Settings and the preview now name each mistake and what is allowed.
- **The release check on `main` works again.** The model inventory export lacked its packages. It now runs on every pull request too.
- The spending caps are tested every night with 10,000 reservations per cap.

### Version 2.4.0: the app and its services stay in step (2026-12-26)

- **After an app update, the old services no longer keep running.** The app compares its version and git commit with the running services and replaces them when they differ. If a production is running, or it can't tell, it asks first. Your data is kept.
- **Old local images can't pose as a new release.** Images now carry their version and commit, and the app uses only those of its own build. `STUDIO_USE_LOCAL_IMAGES=1` turns this check off for developers.
- **If you build the images yourself, use `python scripts/preload_desktop_images.py --build`** (or `make desktop-images`), and build the installer from the same commit. Images built before this version are not used.
- One version number everywhere: `pyproject.toml` is the source, `scripts/sync_version.py` copies it, and CI and the release check it.
- The gateway's `GET /readyz` and `GET /health` answers include `version` and `build`.

### Code clean-up (2026-12-25)

- **`start_app.bat` can be run again while the stack is up.** It compared the running stack with a second layout that no longer exists and refused. The `--condensed` option and the `*-condensed` make targets are gone; use `make up` and `make down`.
- **A Gemini reply cut off at the output limit no longer counts as an outage.** Several in a row could stop all text calls for a minute.
- **Text model metrics count every answered call**, thinking and cached tokens included.
- The largest files are split: the shoot, the production routes, the gateway, the provider calls and the screening page. No route or saved data changes.
- Removed code that nothing used: theFactory's mission models, code generation settings (`LLM_CODEGEN_*`, `OPENAI_REASONING_EFFORT`, `ANTHROPIC_THINKING_*`), `TOPOLOGY_MODE`, its pipeline schemas and one-time scripts.
- The remaining theFactory and HolyGrail titles now say theStudio, including the monitoring alerts and dashboards.

### Industry standards items (2026-12-25)

- **The rights check reads the whole script.** Long material is read in parts; it used to stop after 12,000 characters.
- **The installed app signs its videos with Content Credentials**, with a signer it makes itself.
- **Captions stay up long enough to read.** Each gets time for its length and may run on over silent shots. The screening page names any that are still too fast.
- **Sound:** loudness is measured before it is set, so the mix keeps its dynamics. AAC at 320 kbit/s (was 192).
- **Your creative choices can be saved as a text file** on the production page, with dates (`GET /v1/productions/{id}/creative-record`).
- YouTube's label is now called "AI use", and the app says so. Setup and Settings say that Google keeps prompts for 55 days.
- **Qdrant, Neo4j and the embedding client are removed.** Nothing used them. *Remove everything* still deletes their old volumes. Jaeger is now version 2.

### Fixes from the code quality review (2026-12-25)

- **Nothing is filmed when a reference picture is missing.** A failed picture is tried again. If it still fails, is refused, or can't be read from storage, the run stops before any video is paid for and asks: try again, or film without it. `POST .../produce` and `.../shoot` accept `film_without`.
- **The screening room keeps productions apart.** A list of changes that arrives after you open another production no longer shows, or raises a cap, there.
- **Long steps no longer look like an outage.** The console waits as long as the gateway does (it gave up after 5 minutes), and says the studio is still working when a step takes longer.
- **One unreadable clip no longer stops the review of every other shot.** It is listed for a decision, and carrying on films it again.
- Failed background runs are logged with their cause and shown in plain words. Database start-up failures are logged. A render tool that runs out of time answers 504 with the reason.
- A brief that can't be locked shows what to fix. The audit page says when a source did not load. Saving one key to many roles says how far it got.
- Videos are streamed in the parts the player asks for, instead of the whole file being loaded for every request.
- The screening room opens on the whole film, not on a trailer or cutdown made after it.
- Protocol bus: a message refused because the queue is full can be sent again, and the failed-message list has working pages.
- Settings: saving one key no longer closes the panel of the next one.

### Current Google models, 1080p clips and full spending caps (2026-12-25)

- **Google shut down three of the four media models theStudio used** (Imagen 4, Veo 3.1 preview, Gemini 2.5 TTS preview). Images now use Nano Banana 2.1, video Gemini Omni 1.2 Flash, voices Gemini 3.8 Flash TTS. Music stays on Lyria 3.5.
- **Economy text roles use Gemini Helium** in place of Gemini 4 Hydrogen, at the same price. The console used to save it under an id Google does not have (`gemini-4-helium`); saved settings are corrected when read.
- **Clips are filmed in 1080p.** Grok Imagine stops at 720p when a shot has reference images.
- Thumbnails now follow the character and place references. Narration sends how to speak apart from the words, because the new voice model reads everything else aloud.
- **Writing and review calls count toward the production cap and the monthly cap**, from the first Producer message, by the tokens used. A call that would pass a cap is not made, and the answer says which cap. Estimates include these calls per shot.
- **A dropped connection no longer loses a paid clip.** Status checks and downloads of a video job are tried up to five times before the studio gives up on it and films the shot again.
- Estimates follow today's prices: video by the whole second, music by the piece, Grok Imagine at $0.25 a second (it was set to $0.05).
- **Settings warns when a model setting names a model Google has shut down**, and nothing is sent to it.
- Database migration V019: a spend record can belong to no production (the benchmark).

### Redis 8 (2026-12-24)

- Redis moves from 7.2 to 8.12. It opens existing data as it is. **There is no way back on the same data:** 7.2 cannot read what 8.12 saves. Productions are in PostgreSQL and are not affected.
- The Windows app's first-run key page and start-up errors use studio wording.

### Dependency updates and documentation refresh (2026-12-24)

- 36 Dependabot updates in one change: FastAPI 0.168.3, OpenTelemetry 1.46.2, boto3 1.45.3, TypeScript 7.1.2, Electron 45.8.2, SeaweedFS 4.58, Jaeger 1.60, Alertmanager 0.35.1, docker-socket-proxy 0.5.0 and the GitHub Actions.
- The console image and CI run on Node 26 LTS. Node 24 still works for development.
- **Alertmanager starts again.** It was given a flag it does not have and exited; the pager URL now comes from a file written at start.
- **Release signing** uses cosign 3 bundles (`*.sigstore.json`) instead of separate signature and certificate files.
- Documentation brought up to date with everything merged since 2026-12-21; the settings reference now lists the less common settings.

### Watch single shots, save videos, open them in your own player (2026-12-24)

- **Each shot plays in the shot board** as soon as it is filmed, with every take, while the rest is still being made.
- **Save video** on every cut and take. The desktop app asks where to put the file; a browser downloads it.
- **Open in my player** (desktop app) opens a temporary copy in the app Windows uses for videos, such as VLC or Media Player. The copies are cleared at the next start. The app writes video files only, whatever it is sent.
- `GET /v1/productions/{id}/assets` accepts `limit` (up to 1000), so long films list more of their takes.

### Dark by default (2026-12-24)

- The console opens in the dark style on every PC. Light, or following Windows, is a choice in Settings, Appearance.

### Screening notes change the cut (2026-12-24)

- **Notes become a list of changes.** After you send a cut back, the Director reads your notes and lists which shots to film again, shorten, leave out or bring back, and what to do with narration, music or the look of a character or place. Each change has a price. What the studio can't do is listed with the reason.
- **Nothing is filmed until you agree.** Untick what you don't want. The total has to fit the production's cap and the monthly cap; the screening room offers to raise the production's cap when it does not. Carry on and Shoot are refused while notes are waiting.
- **Only what you agreed to is made again.** Other shots keep their clips and are not reviewed or paid for twice. The new cut comes back to the screening room.
- A shot's earlier wording is kept in its history (`metadata.revisions`), and you can add notes while a production is still being made.
- New routes: `GET` and `POST /v1/productions/{id}/changes`, `POST /v1/productions/{id}/apply-changes`.

### Error sweep and code review (2026-12-24)

- **A clip that failed review can no longer ship.** When Creative QC asked for a redo and the redo was not filmed, the failed clip passed. The run now stops for a decision. A take you chose yourself is never replaced.
- **Stopped shoots can carry on.** Carry on films rejected shots again, and a production that hits its cap during the shoot shows Raise the cap. Before, both were dead ends.
- **Spending stays bounded.** An error or a storage failure during a shoot stops it, instead of leaving other shots generating. A malformed provider answer is charged at its estimate. A `STUDIO_MONTHLY_CAP_USD` that is not an amount now stops spending; it used to mean no cap.
- **Claude models can write whole scripts.** Replies were limited to 900 tokens, which cut scripts and shot lists short.
- **Briefs lock when only the length is set.** Length and tier now stay in step.
- **Provider keys are kept.** The console's default key file moved from `~/.thefactory/vault.json`, which theFactory also writes, to `~/.thestudio/vault.json`; existing keys are carried over. Entries saved under another admin key are no longer erased, and the Docker volume is writable by the console.
- **Screening room.** The timeline shows the shots of the cut on screen, and the player can seek (HTTP `Range`).
- **Long productions** no longer lose files past a fixed list limit in review, sound, render or cleanup.
- Smaller fixes: odd Producer replies are read safely, failed storyboard frames are tried again, the script step waits for a running job, a failed background shoot is recorded, and the script's outcome survives a reload.

### A new look, and a Producer you can talk to (2026-12-24)

- **Start with the idea.** Home and Productions open with one box, "What do you want to make?". The idea becomes the first message to the Producer and gives the production its working title.
- **The Producer talks like theFactory's PM did.** It welcomes you, reacts to the idea and asks one or two questions as cards, with a suggested answer, what the choice changes and room for your own answer. "You decide the rest" accepts the suggestions.
- **The conversation is saved** on the production (`metadata.producer`), so it survives a reload. Picked answers go straight into the brief, even when no language model answers (`answers` on `/producer`). If a message fails, your words stay in the box.
- **The production page follows the work.** Conversation beside a live brief with estimate and suggested cap; after the lock, the Producer says where things are, with the next button beside it. A run that stopped can be carried on from the page.
- **New design system** ([docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md)): blue, in line with Windows 11, light and dark. It follows Windows, or your choice in Settings, Appearance.
- **Every page restyled** in plain words, with factory wording, all-capitals labels and duplicate buttons removed. Agents is now Crew and the audit log is Activity log.
- **Accessibility:** the Playwright suite runs axe on every page in both color modes.

### Windows app, installer and uninstaller (2026-12-23)

- The installer adds an *Uninstall theStudio Console* icon to the desktop, and the uninstaller removes it (from theFactory v2.5.0).
- The uninstaller and tray now say what belongs to theStudio (productions, media, key vault) instead of "factory data" and "missions".
- Fix: the desktop app no longer reuses local images named for theFactory. With both products at the same version on one PC it would have run theFactory's services as theStudio's.
- Fix: `PGBOUNCER_HOST_PORT` is `5534` in `.env.example`, as in Compose. The old value, `5432`, stopped the installed app from starting next to another PostgreSQL.
- Fix: the desktop app's own certificate generator adds the key identifiers Python 3.14 requires. Without them the installed app never got past *Wait for services*; the earlier certificate fix covered only the scripts.
- Fix: the desktop app creates separate operator and internal service keys. It used one value for both, which cost the gateway its internal role, so a new install started but could not load productions, spend or alerts.
- TLS certificates for the installed app are kept in `%APPDATA%\theStudio Console\tls` instead of the install folder (`FACTORY_REDIS_CERTS`, `FACTORY_POSTGRES_CERTS`).
- A console page that fails to load or crashes is recorded locally and can be reloaded, instead of leaving an empty window.

### Film playbooks and a shared status sheet (2026-12-23)

- **Playbooks for five project types.** Stories, explainers, faceless videos, ads and music videos each have a core playbook. Every role that works from it always gets its sections; no search is involved.
- **26 how-to guides in the knowledge lake** (openings, shots a video model can make, character consistency, dialogue, narration, sound, captions, flashing safety and more). A search in PostgreSQL gives each role up to three that fit its job. Written in the studio's own words, with sources and a review date in each pack.
- **Production status sheet.** Before each job on a production, a role reads what was decided, what is finished, what is still open and what comes next, straight from the records. Creative QC and the Art Reviewer are not shown their own earlier verdicts. The production page shows the same sheet (`GET /v1/productions/{id}/status-sheet`).
- **Legal gets neither**, so its verdict rests on the material alone. If the sheet or the lake cannot be read, the role works from its task alone.
- Prompts are longer again, so each text model call costs somewhat more.
- Migration V018 adds `knowledge_packs`, `knowledge_revisions` and `knowledge_documents`.

### Full personas for all 38 roles (2026-12-23)

- **Every role has its own persona:** background, traits, methods, the standard its work is held to, the mistakes it avoids and what it works from. Before, traits and background were shared by type of role and 21 roles had one working method.
- **Guidance by project type and look.** Each role has guidance for stories, explainers, faceless videos, ads and music videos; the picture roles also have it for lifelike, stylized and animated work. The 12 roles that make model calls get it in their prompts: Legal by type only, and the Director of Photography's rewrites by look only.
- **Models get the whole persona.** The system prompt used to cut lists at five items. The Head Writer now also carries the craft of the Screenwriter, Dialogue Writer and Hook Writer, and Creative QC that of Continuity and Safety.
- **Clearer scoring for the reviewers.** The Art Reviewer and Creative QC are told what each score means, matching the pass marks in the code.
- **Agents page.** Shows the full persona, the guidance by project, and whether an AI model reads it. Long lines wrap instead of being cut off.
- Text model calls send somewhat longer prompts, so each costs slightly more.

### Fixed - Local TLS certificates (2026-12-23)

- The certificate scripts now add the key usage and key identifier extensions that Python
  3.14 requires. Without them services refused the Redis connection, which also failed the
  nightly Live Stack Gate. Old certificates are replaced the next time
  `scripts/generate_dev_tls_certs.sh` or `.ps1` runs; restart `postgres`, `pgbouncer` and
  `redis` afterwards.

### The idle studio roles now work (2026-12-23)

- **Creative plan before the script.** The Director, Production Designer and Audience Analyst plan each production, and the Researcher gathers facts for narrated ones. Legal checks the plan. The writers follow it, and its look goes into every storyboard, reference, shot, QC and thumbnail prompt. Episodes of a series share one style guide.
- **Fact check.** Narrated scripts are checked by the Researcher; a claim found to be wrong sends the draft back.
- **Art review before any video is paid for.** The Art Reviewer checks each reference image, with one automatic redo. A second rejection stops the run for a decision. `redo_references` on `/produce` and `/shoot` makes new versions; the console shows both choices.
- **Finished-cut review.** The Mix Reviewer and the Director leave notes in the screening room. They never block a cut.
- **Color matching.** The render evens out small color differences between shots of one place (`STUDIO_COLOR_MATCH`, on by default).
- **Character voices** from the brief reach the prompts of dialogue shots.
- **Agents page.** Roles show as busy only while a step is running, instead of being guessed from the production's status, and each role says how its job gets done. Factory wording (pods, missions, synthesized) is gone, and the key setting shown for a role is the real one.
- **Factory leftovers removed:** the twelve factory prompt assets, the PM, CEO and pod constants in the gateway, and factory wording in the model routing reasons. The protocol bus accepts `STUDIO-NN-…` sender ids.
- **Unused document libraries removed** from the orchestrator (`pypdf`, `python-docx`, `python-pptx`): nothing imports them. This clears CVE-2026-150312 (`pypdf`) and CVE-2026-137940 (`pillow`, installed through `python-pptx`, no fixed release yet).
- A production now makes a few more model calls: four or five before the script, one per reference image and two after the render.

### Documentation rewritten for theStudio (2026-12-21)

- Every reference, guide, runbook and policy in `docs/` and the root documents (README, AGENTS, CONTRIBUTING, SECURITY, MIGRATION, CLA, Code of Conduct) now describes the movie studio: productions, the 38-role roster, the render worker, media providers, spend controls, provenance and the theStudio ports. theFactory-era copies are kept in `docs/archive/factory-era/`.
- New references: `docs/SECURITY_COMPLIANCE_MODULE.md` lists the studio's content, money and platform controls; `MIGRATION.md` has a theFactory → theStudio section; `docs/CURRENT_TODO.md` lists the factory-era names still in code (metric names, bucket, stream, tray labels).
- Fix: the Compose network `hgr-network` no longer has a fixed name. theStudio and theFactory both named it `hgr-network`, so running both stacks on one machine put their containers on one network where `postgres`, `redis` and `orchestrator` could resolve to either stack.
- `scripts/validate_documentation.py` checks the roster diagram against `studio/roster.py` instead of factory agent ids; `scripts/generate_build_map.py` writes a dated theStudio build map.
- Numbered master index and document version control: every current document carries `Document number: TS-<section>.<nn>` and `Document version: <major>.<minor>` (2.0 for this rewrite; 1.x was theFactory). `scripts/generate_doc_index.py` builds the numbered table of contents in `docs/DOCUMENTATION_INDEX.md`; `docs/DOCUMENT_HISTORY.md` records every version, and the docs validator fails on a stale index, a duplicate number or a version without a history row. Rules in `docs/DOCUMENTATION_STANDARDS.md`.

### Modern code standards (2026-12-21)

- Runtimes: the console image moves from Node 22 on Alpine 3.20 (out of support since April 2026) to Node 24 on Alpine 3.24, and the Python services from Python 3.11 on Debian 12 to Python 3.14 on Debian 13. CI, docs, `requires-python`, ruff and mypy target the new versions. **Local setups need Python 3.14 and Node 24.**
- Dependabot also updates the Dockerfile base images and the images in `deploy/` compose files.
- Ruff checks more rule families (pyupgrade, ruff, async, simplify, timezone, logging), all Python is ruff-formatted, and CI fails on unformatted code. The format commit is listed in `.git-blame-ignore-revs`.
- mypy is clean (162 errors before) with untyped function bodies checked, and runs in CI.
- Mission Control: `npm run lint` runs TypeScript and ESLint 10 with the Next.js, React Hooks and jsx-a11y rules, zero warnings allowed. Pages load data through a shared `useLoadData` hook, and state that effects used to copy around is derived during render.
- Fixes found on the way: fire-and-forget cost-ledger writes keep a reference until they finish (an unreferenced asyncio task can be garbage collected mid-write); the render master write no longer blocks the event loop; the protocol bus sparkline keeps sliding when no events arrive; the command palette's search box is announced as a combobox.
- Removed the `restore-full-readme` workflow, a theFactory leftover that would replace the studio README with the factory one.

### Narration: a narrator for explainers and faceless videos (2026-12-20)

- Shots carry a `narration` line (voice-over), kept in the shot's metadata. The Head Writer gives nearly every shot one for explainers and faceless channels and may use it elsewhere; the Script Editor checks that each line fits its shot and that a narrated type has narration, and Legal reads it with the script. Without a writing model the fallback script narrates the logline and beats.
- A narration pass (`studio/narration.py`, `studio_narration.py`) runs after Creative QC: one Gemini TTS line per narrated shot in one narrator voice (the brief's `narrator_voice`, one of Gemini's prebuilt voices, or Charon), each reserved, reviewed and charged like any job. A missing line stops the production run for a person before the render; lines that run past their shot are reported.
- The render places each line at its shot's start, captions narration like dialogue, and lowers the score to -22 dB under a narrator. Shots with narration and no dialogue ask the video model for no on-screen speech.
- The shot-list estimate prices voice on narrated seconds (dialogue comes with the clip). The console's shot board shows narrator lines.

### Fixes from the code review: spend accuracy and fail-closed checks (2026-12-20)

- Veo clips that send reference images are billed as 8 s; the estimate, the reservation, the recorded cost and the clip length now use 8 s too (`providers/gemini.py` `video_seconds`), and the shot-list and runtime estimates price billed clip lengths (`cost.billed_clip_seconds`).
- A job the provider already billed is charged even when it leaves no asset: storing or recording fails, or a long-running Veo or Grok job is lost after it was accepted (`ProviderCharged`, `storage_spend.settle_without_asset`). Only jobs nothing was bought for release their reservation.
- One job per production: shoots, QC, production runs, renders, storyboards and media cleanup share one hold, so a shoot started from the console during a production run answers 409 instead of generating the same shots twice.
- Reservations left open by a job that died (restart, crash) settle at their reserved amount after 30 minutes, when the next shoot starts or the spend summary is read, and their running takes are marked failed (`storage_spend.settle_interrupted`).
- A prompt goes to a paid provider only after Legal's model has read it; the phrase screen alone holds the prompt for a person unless `STUDIO_ALLOW_PHRASE_ONLY_PROMPTS=1` (dry runs are exempt).
- Creative QC no longer passes shots it could not review: each one becomes a decision unless `STUDIO_ALLOW_UNREVIEWED_QC=1` (dry runs are exempt). Claude now receives QC keyframes and references as image blocks.
- CI: the Performance Smoke gate creates and reads productions instead of calling the removed missions API (red since PR 10c). The Locust profile and reliability qualification do the same; dead mission scripts (`phase13_smoke.py`, `prove_end_state_live.py`, `prove_remaining_live.py`, `language_coverage_batch.py`) and the console's unused `listMissions` are removed.

### First production guide (2026-12-20)

- `docs/setup/05-first-production.md` replaces the old first-mission guide: API keys, the console vault, spend caps, a no-cost dry run, the first real production and signed Content Credentials.
- Fix: Settings shows **Apply this key to all role slots** again for the `STUDIO-*` role slots (it only matched the old `AGENT-*` names, so the Gemini key had to be pasted 38 times).

### Signed C2PA Content Credentials on masters (2026-12-20)

- The render worker signs every master with C2PA Content Credentials (c2pa-python 0.39.2) when a certificate chain and key are mounted from `deploy/c2pa` (`RENDER_C2PA_CERT_PATH`, `RENDER_C2PA_KEY_PATH`, `RENDER_C2PA_ALG`). The claim marks the media as generative-AI made and carries the provenance-manifest digest; the worker verifies the signed file and reports its state, and `/readyz` says whether signing is on.
- The provenance manifest and master record now carry `c2pa_signed` and the signing result. A failed signature blocks approval; no certificate leaves masters unsigned, as before.
- `scripts/make_c2pa_cert.py` makes a local signer (untrusted by public verifiers; use a C2PA-trust-list certificate for public trust).
- Fix: a cut with no sound at all no longer fails in FFmpeg (loudnorm is skipped on pure silence).

### Sound pass: effects and a score (2026-12-20)

- ElevenLabs sound effects (`studio/providers/elevenlabs.py`, model `eleven_text_to_sound_v3`): the studio's sound-effects provider. The key comes from the console vault slot `ELEVENLABS-API-KEY` or `ELEVENLABS_API_KEY`, per request, and is never stored. Settings shows the provider and its terms (commercial use where the plan allows it, only combined with other material).
- A sound pass (`studio/sound.py`, `studio_sound.py`) runs after Creative QC: one effects-and-ambience cue per shot (lower under dialogue) and an original instrumental score when the production has none. Each job reserves its cost and goes through Legal; a missing provider, refusal, failure or the cap is reported and never stops the production.
- The render mixes effects under each shot, and repeats a score that is shorter than the cut.
- Planning rates: `sfx_per_item` is now $0.06 and `sfx_per_second` $0.009 (40 ElevenLabs credits a second).

### Long films render in staged jobs (2026-12-20)

- The render worker takes staged jobs: `POST /jobs`, then one `PUT /jobs/{id}/inputs/{name}` per file, `POST /jobs/{id}/render`, `GET /jobs/{id}/master` and `DELETE /jobs/{id}`. Inputs stream to a disk volume (`render-jobs`, `RENDER_JOBS_DIR`) with per-file (`RENDER_MAX_INPUT_BYTES`) and per-job (`RENDER_MAX_JOB_BYTES`, 40 GB) limits, and the master is downloaded as a file (`RENDER_MAX_JOB_OUTPUT_BYTES`, 20 GB) with its SHA-256 checked. Jobs older than `RENDER_JOB_TTL_SECONDS` are swept.
- The orchestrator renders every master this way and reads each input only when it is uploaded, so a full film no longer has to fit in one request or in memory. Masters over 256 MB are uploaded to object storage from disk, multipart (`object_store.put_file`).

### Features: acts, per-act screenings and a trailer (build-out PR 13, 2026-12-20)

- Features (the Feature tier, or 30 minutes and up) are outlined as acts with sequences (`studio/feature.py`), then written sequence by sequence, so the hierarchy is act, sequence (chapter), scene and shot. Without a writing model the outline falls back to three acts (a quarter, a half, a quarter) over the synopsis. Scenes keep their act in `production_scenes.metadata_json`.
- The render makes one master per act (16:9, with that act's chapter markers) next to the full masters, and a trailer of up to two minutes from the best-scored shots of every act but the last, so the ending stays hidden.
- Per-act screenings: `GET /v1/productions/{id}/acts` and `POST /v1/productions/{id}/acts/{n}/review`. Approving an act keeps the film in review; notes on an act send it back. The film can be approved only once every act's newest master is approved, so a new render means screening the acts again.
- Screening shows act and trailer tabs, each act's decision, and act-level approve and send-back buttons.

### Media storage policy and the story bible (build-out PR 12b, 2026-12-20)

- Storage policy (`studio/storage_policy.py`, `studio_storage.py`): a size limit per media kind, checked before generation or rendering stores a file, and a retention window (14 days by default) for media the production no longer uses. `STUDIO_STORAGE_POLICY_JSON` overrides both.
- `POST /v1/productions/{id}/cleanup` previews which takes, superseded renders, voice lines, music beds and thumbnails can go, and with `dry_run: false` deletes them from object storage (every version, for versioned buckets) and marks their rows `purged://`. References, storyboards, the cut's takes and the newest master of each shape are always kept, and a file another kept asset shares stays. Nothing runs it on a timer.
- Story and style bible (`studio/bible.py`, `GET /v1/productions/{id}/bible`): characters, places, look, tone, chapters and content rules, each subject with its reference images and any it is missing.
- Series: a brief can name its `series`. The shoot reuses an earlier episode's character and location references for the same subject (by name, or a close description) at no cost, so recurring characters keep one look.
- `GET /v1/studio/references?q=` searches earlier references by name and description (a text search over what each was made from, not a visual search).
- Asset rows record their stored size; the cut skips purged files.

### Episodes: chapters, cutdowns and thumbnails (build-out PR 12a, 2026-12-20)

- Episodes and features are outlined into chapters first, then written chapter by chapter (`studio/episode.py`, `studio_writing.py`), so no single model call holds a long script. Scenes keep their chapter in `production_scenes.metadata_json`, and the shot plan returns it.
- The render worker embeds chapter markers in the master (an FFMETADATA input mapped as the master's chapters) and probes them back; a master whose markers are missing fails the technical check. The render report carries the chapters, YouTube chapter lines and any reason YouTube would not show them (fewer than three, or one under 10 s, which are merged first).
- Episodes get two vertical cutdowns (a teaser from the opening and the best-scored shots), rendered as 9:16 masters with captions and provenance.
- The Platform Packager makes a thumbnail from the best-scored shot against its character references (`studio_package.py`), with the spend reserved; a refusal, a missing key or the cap falls back to the shot's storyboard frame.
- Screening shows chapter buttons, cutdown labels, YouTube chapter warnings and the thumbnail.
- Fixed: the script record dropped the writer's `vfx` flag.

### Grok Imagine and multi-model routing (build-out PR 11, 2026-12-20)

- Added xAI Grok Imagine as a second video model (`studio/providers/xai.py`). Its key comes from the console vault slot `XAI-API-KEY` or `XAI_API_KEY`, per request, and is never stored. Cost comes from xAI's billed ticks, else the `xai_video_per_second` rate.
- The media registry holds several providers per kind. `studio/routing.py` routes each shot by type (dialogue, long, vfx, or its style); `STUDIO_VIDEO_ROUTES` overrides the table.
- `STUDIO_COMPARE_TAKES` (`off`, `sample`, `all`) or a production's `metadata.compare_models` adds an alternate take from the other model. Creative QC scores both, keeps the winner on the shot and reports `model_comparisons` and `model_wins`; the cut uses the winner unless a take was selected. A model that fails every attempt hands the shot to the other one.
- The writer can mark shots `"vfx": true`; those go to the VFX Specialist, now online (`BUILD_PROGRESS` 11).
- Console: an xAI video key slot in Settings, `xai` as a vault provider, and the model picker now works for `STUDIO-*` role slots.

### theStudio is studio-only (build-out PR 10e, 2026-12-20)

- Qdrant is the one vector store: removed the Milvus service, volume, adapter, `pymilvus`, its settings and readiness probe, and the console's Milvus card.
- Removed about fifty settings and env vars the software pipeline used (LangGraph, Mission Flow v2, RQCA, sandbox, equivalence, standards research, agent scaling, intake DLQ, pod-worker service keys and others) from the orchestrator settings, `.env.example`, compose files, `check_env.py`, `rotate_secrets.sh` and the desktop env generator. Compose and `.env.example` list the 38 per-role `STUDIO_NN_ROLE_SERVICE_API_KEY` keys.
- Mission metrics and alerts became production metrics: `studio_production_transitions_total`, `studio_production_outcomes_total`, `studio_productions_active` and `studio_production_last_transition_timestamp`, with the `ProductionStalled` and `ProductionCancellationsHigh` alerts and a Production Lifecycle dashboard.
- Rewrote AGENTS.md for the studio.

### theStudio roster is studio-only (build-out PR 10d, 2026-12-20)

- The 38 studio roles are the only agent roster. Removed the 43 factory agents, the `STUDIO_MODE` flag, the factory-to-studio mapping and the software personas, standards and language maps.
- Agent integrations bind roles to production topics (`production.status.*`, decisions, review verdicts, asset submissions) and to the stores each department uses; model routing follows each role's tier.
- Model calls with no known role fall back to the Director. Removed the mission-flow constants and software prompt helpers from `llm_delegation`.
- Per-role service keys use `STUDIO_NN_ROLE_SERVICE_API_KEY` env vars, which the orchestrator now reads; `generate_agent_service_keys.py` writes one per studio role.

### theStudio operations run on productions (build-out PR 10c, 2026-12-20)

- The Agents page, heartbeats, alerts and the operations feed now read productions. Each production keeps the roles of its current stage busy (`studio/workload.py`) until it waits on you; the summary reports productions by status and the ones waiting on you, and the alert `productions-waiting-on-you` replaces the mission alerts.
- `/v1/operations/agents` takes no query parameters; agent records carry `active_production_ids` and the snapshot carries `production_backlog`. `/v1/operations/events` returns production activity.
- Removed the mission, pod-assignment, LogicNode and build-artifact storage modules, mission attention, the mission vault, agent scaling, project identity and model experiments. The old mission tables stay in the database, unused.
- Removed the mission qualification scripts (dedicated-agent canary, LangGraph matrix, mission artifact qualification, protocol-bus mission battery, demo missions) from the weekly qualification run, the promotion policy and the Makefile.

### theStudio removes the software pipeline (build-out PR 10b, 2026-12-20)

- Removed the mission intake stream, Mission Flow v2, the lifecycle engine, LangGraph, the code-generation prompts and generators, runtime QC, the sandbox runner and language images, the dependency provisioner, the equivalence checks and the brownfield benchmark, with about 60 orchestrator modules and their tests.
- Removed the `pod-worker`, `audit-worker` and `agent-runtime` services and `deploy/docker-compose.full-dedicated-agents.yaml`. Nothing in the stack mounts the Docker socket. The orchestrator image no longer ships the Docker CLI or git.
- The gateway no longer serves `/v1/missions*`, `/v1/builder/preview`, LogicNodes, pod assignments or projects; the orchestrator `/health` drops mission counts and readiness is Redis, the database and the protocol bus.
- CI builds and publishes `render-worker` instead of the removed services, drops the sandbox-image job, and floors coverage on spend, productions, cost, rights, provenance and the render worker. The live stack gate now creates and reads a production.
- The desktop installer pulls only the studio images.
### theStudio strips the software console (build-out PR 10a, 2026-12-20)

- Removed the software-factory console pages (Chat, Missions, Mission History, Builder, Repo Import, Projects, LogicNodes, Performance), their local API routes (builder, PM, repo, review approvals, open-in-VS-Code, mission state) and their helpers and tests.
- Home is now the studio overview; the header, command palette, shortcuts, tour, tray menu, footer and audit log point at productions and screening.

### theStudio console (build-out PR 9, 2026-12-20)

- Added the Productions pages: the Producer chat, brief, rights check, brief lock with a cap, script and shot board with QC scores, estimate approval, the production run with live status, a cost meter and the asset library.
- Added a shot timeline to the Screening player and a media-providers panel to Settings.
- Added the gateway routes the console needs (`/v1/productions/...` steps, `/v1/studio/spend`, `/providers`, `/benchmark`). The console adds vault keys to model-backed steps only; QC, the production run and the benchmark now use them.

### theStudio provenance and AI labels (build-out PR 8b, 2026-12-20)

- Every generated asset records its provider, model, terms and a prompt digest; every master gets a provenance manifest, embedded `ai_generated` and digest tags, and its platform's AI-disclosure step.
- Approval refuses masters without provenance. Added `GET /internal/productions/{id}/masters/{asset_id}/provenance` and the gateway route; the Screening page shows the AI label to set at upload.

### theStudio Creative QC and production run (build-out PR 8, Milestone 1, 2026-12-20)

- Added Creative QC: keyframes from the render worker are scored against the brief and the references; failed shots are regenerated once with the reviewer's fix, safety problems and repeat failures become decisions.
- Added `POST/GET /internal/productions/{id}/produce` (shoot, QC, render in one run) and `POST .../qc`.
- Added the test-brief benchmark (migration V017, `POST/GET /internal/studio/benchmark`) so model and prompt changes can be compared run to run.

### theStudio render and screening (build-out PR 7, 2026-12-20)

- Added `services/render-worker`: FFmpeg on a network with no route out, file-only protocols, timeouts and resource limits. It cuts clips, mixes voice and music, normalizes loudness, burns captions and measures every master.
- Added `studio/edit.py` and `studio_render.py`: one master per shape the brief's platforms need, a technical check from the worker's measurements, and screening decisions (`approve` delivers, `changes` sends the cut back with notes).
- Added `/internal/productions/{id}/render`, `/masters`, `/assets/{asset_id}/content` and `/review`, the gateway's `/v1/productions` routes, and the console's Screening page.

### theStudio shot production (build-out PR 6, 2026-12-20)

- Added the shot engine: `POST/GET /internal/productions/{id}/shoot` makes character and location references, then shoots every planned shot in parallel with takes, one retry on provider errors and decisions for refused prompts.
- Added per-job spend reservations (migration V016, `storage_spend.py`) checked against the production cap and a new monthly cap, `STUDIO_MONTHLY_CAP_USD`. `GET /internal/studio/spend` reports the month.

### theStudio media providers (build-out PR 5, 2026-12-20)

- Added Gemini API adapters (`studio/providers/gemini.py`): Imagen 4, Veo 3.1 Fast (long-running job with polling and download), Gemini TTS (PCM wrapped as WAV) and Lyria 3.5, with configurable model ids and an injectable HTTP transport.
- Added `studio_generation.py`: Legal reviews every prompt, a refused prompt is rewritten once and then escalated, bytes are stored in object storage and the asset records prompts, reviews, cost and terms.
- Added `POST /internal/productions/{id}/generate`, `POST /internal/productions/{id}/storyboard/generate` and `GET /internal/studio/providers` (models, prices, commercial-use terms). `STUDIO_MEDIA_PROVIDER=dry-run` generates placeholders.

### theStudio script and storyboard (build-out PR 4, 2026-12-20)

- Added `POST /internal/productions/{id}/script`: the Head Writer drafts a scene and shot list fitted to the target runtime, the Script Editor reviews it (rule checks plus a model review, up to two revisions), Legal reviews the script, and the result becomes the shot plan with one storyboard frame prompt per shot.
- The Line Producer re-prices from the shot list and stops the production when it passes the cap; `POST /internal/productions/{id}/approve-estimate` approves a covering cap. A production on hold cannot enter `in_production`.
- `studio/brief.py` gains `screen_text_for_rights` for scripts and prompts.

### theStudio live roster (build-out PR 3, 2026-12-20)

- Added `STUDIO_MODE` (on in compose and `.env.example`): the 38-role studio roster becomes the live roster for heartbeats, health, agent integrations and the Agents page; the factory roster stays loaded for the mission pipeline.
- Added film-production personas (`studio/personas.py`), per-role model tiers (`STUDIO_MODEL_TIER`) and build status (`ONLINE_IN_BUILD_PR`); studio ids resolve to models and accept per-role overrides.
- The Agents page shows each studio role's model tier and marks roles that are not built yet as planned.
- The Producer and Legal and Clearances call models under their studio ids.

### theStudio Producer intake (build-out PR 2, 2026-12-20)

- Added the Producer chat (`POST /internal/productions/{id}/producer`) with a model turn on the PM route and a deterministic fallback (`studio/producer.py`, `studio_intake.py`).
- Added a runtime-based estimate (`cost.estimate_from_runtime`, `GET /internal/productions/{id}/estimate`) that prices storyboard frames, sound effects and QC review as well as video, references, voice and music; `STUDIO_RATES_JSON` overrides the default Gemini-based rates.
- Added the Legal and Clearances rights review (`POST /internal/productions/{id}/rights-review`, `studio/rights.py`): a model check for named people, characters, brands and lyrics, bound to a digest of the brief. Locking now needs a clear review of the same brief or a recorded written override, and the server prices the brief itself.

### theStudio production data model (2026-12-20)

- Added stored productions: migration `V015_productions.sql` (productions, scenes, shots, assets, takes), `storage_productions.py`, pure rules in `studio/production_records.py`, and the `/internal/productions` API in `routes/productions.py` (create, list, read, update, brief lock with cost approval, shot plan, assets, takes and take selection). Spend is checked against the approved cap on every take and asset.
- Added the `PRODUCE_VIDEO` mission type with aliases `VIDEO`, `FILM` and `PRODUCE`, its CEO routing strategy, and its place in `docs/MISSION_TAXONOMY.md`.
- Storage and route tests run against a real PostgreSQL 16 started by the test fixture.

### theStudio foundation (2026-12-20)

- Forked from theFactory v2.3.0 as theStudio, an AI movie studio. See `docs/STUDIO_FOUNDATION.md`.
- Added the studio domain layer in `services/orchestrator/orchestrator/studio/`: 38-role studio roster with a factory-to-studio mapping, Short / Episode / Feature production tiers, the Producer's production brief with a rights screen and `brief_to_sow`, platform delivery specs with a master check, shot planning on the existing slice-wave scheduler, a per-production cost estimate and budget gate, and a fail-closed media provider registry with a dry-run provider.
- Rebranded the console and desktop app to theStudio Console (`com.thestudio.console`), and isolated it from theFactory: compose project `thestudio`, desktop compose project `thestudio-app`, published images `thestudio-*`.
- Rewrote `README.md` for the studio.
- Moved theStudio to its own host ports so it can run next to theFactory: console 3200, API gateway 8200, orchestrator 8201, MCP 8202, dashboard 8280, Redis 6480, Qdrant 6434, Neo4j 7574/7787, Postgres 5533, PgBouncer 5534, object store 9100, Milvus 19630/9191, Jaeger 16786, OTLP 4417/4418, desktop embedded port 47731. Container-internal ports are unchanged.

### Live Human-User Browser & Brownfield UI Validation + Remediation (2026-12-11)

#### Added
- **Live human-operator desktop & `/repo` validation evidence:** Verified multi-slice HTML5 **Dungeon Chomp** (`mission-7f75d04d-054a-4a55-a2da-7cf5cba6c534` → `COMPLETE`, `browser-smoke PASS` with 291 frames / 7 clicks / 793,311 draw calls after 1-attempt surgical repair, `$0.3121` vs `$0.2499` quote / `$0.9996` cap with `Keep going`) plus three live `/repo` ZIP brownfield flows: `c_buffer_lib` (`mission-fcaa17f0` → `COMPLETE`, `PRESERVED`, off-by-one `needed + 1 > sb->cap` fixed in `src/strbuf.c`), `flask_legacy_py` (`mission-46132fb2` → `VERIFIED` / `Blocked: Preservation`, 2 repair attempts rolled back safely), and `port_cli_py_to_go` (`mission-9eb751fd` → `COMPLETE`, Python → Go `10/10` behavioural equivalence `passed`).
- **`PORT` target-language selector in Mission Control `/repo` (`apps/mission-control/app/(shell)/repo/page.tsx`, `apps/mission-control/app/api/repo/review/route.ts`, `apps/mission-control/app/lib/api-client.ts`):** Added `#repo-target-language` selector across all 20 supported languages for `port` mode, forwarded `targetLanguage` / `target_language` through `reviewRepo`, and honored explicit `target_language` in `/api/repo/review`.

#### Fixed
- **Signed approval HMAC timestamp normalization (`apps/mission-control/app/lib/server/review-approvals.ts`):** Added `normalizeApprovedAt()` inside `computeApprovalHmacDigest` so JS ISO timestamps (`...Z`) match orchestrator/Postgres `+00:00` / microsecond serialization without signature mismatch.
- **Global keyboard shortcuts capturing form inputs (`apps/mission-control/app/components/keyboard-shortcuts.tsx`):** Added `isEditableTarget()` guard so shortcuts (`Ctrl+A`, `c`, `r`, etc.) do not fire inside `INPUT`, `TEXTAREA`, `SELECT`, or `contentEditable` elements.
- **Brownfield sliced codegen bundle assembly & `__pycache__` filtering (`services/orchestrator/orchestrator/mission_flow_v2/phases_build.py`, `services/orchestrator/orchestrator/workspace.py`, `apps/mission-control/app/api/repo/archive.ts`):** Populated `merged_fields["generated_code"]`, `files`, and `file_count` from `bound_ws.build_source_bundle_excerpt()` when `generated_output` omits files, and excluded `__pycache__` / `.pyc` / `.pyo` artifacts from both workspace excerpts and `.zip` ingestion.
- **Headless PM clarifying questions on backend/CLI filenames (`services/orchestrator/orchestrator/llm_delegation/text.py`):** Stripped source filenames (such as `app.py`) before checking UI tokens and skipped web UI questions on headless backend/CLI/library requests without explicit UI keywords.
- **`MIGRATION_NOTES.md` language & preservation resolution (`services/orchestrator/orchestrator/sliced_execution.py`):** Resolved `target_language` across `port_target_language`, `generated_output.language`, `requested_target_language`, `inferred_requested_target_language`, contract/feature fields, and `preservation` across `preservation_report`, `runtime_qc_report.preservation_gate`, and `runtime_qc_report.preservation`.
- **Multi-file non-Python `PORT` signature verification (`services/orchestrator/orchestrator/equivalence_verifier.py`):** Parsed multi-file `## FILE ` bundles via `parse_file_tree` in `_check_language_content_signature` and inspected non-`.py` source files (when present) for non-Python target languages instead of matching leftover Python files in the bundle.
- **Mission Output & Slice UI polish (`apps/mission-control/app/lib/mission-status.ts`, `OutputHeader.tsx`, `lib/slice-delivery.ts`, `DeliveryPanel.tsx`, `MissionProgressPanel.tsx`, `missions/detail/page.tsx`, `app/globals.css`):** Improved `missionTitle()` fallbacks, wired `OutputHeader` `Accept Code` disabled state to `isCompletionBlocked(mission)`, marked single-shot `COMPLETE` planned slices as `DELIVERED`, distinguished `delivered` vs `committed` slice counts, and allowed `.phase-step` pill text wrapping on narrow cards.
- **Live brownfield benchmark script schema & polling alignment (`scripts/run_brownfield_benchmark.py`):** Sent `prompt`, `mission_type`, `source_code`, compact `<4096B` `metadata`, and `Idempotency-Key`, polled `state` (recognizing `VERIFIED` + `MISSION_COMPLETION_BLOCKED`), read `runtime_qc_report` from `chain-trace`, and fell back to `resolve_internal_service_api_key()`.
- **Full-page Mission Control QC remediation pass (`services/orchestrator/orchestrator/routes/missions.py`, `services/orchestrator/orchestrator/workspace_api.py`, `services/api-gateway/api_gateway/routers/missions.py`, `apps/mission-control/app/`):** Added whitelisted `PATCH /missions/{mission_id}` / `PATCH /v1/missions/{mission_id}` for inline mission rename (with `operator_name` precedence and cancel `onMouseDown` fix), filtered `__pycache__`/`.pyc`/`.pyo` out of `workspace/tree` and `useArtifactData.ts`, added `extractStatusLabel()` in `status.tsx` to strip boolean JSX children from `StatusBadge` and fixed `.mission-item` overflow wrapping on `/missions`, demoted `OperatorUnlockForm` heading to `<h2>` on `/settings`, fixed swapped table `aria-label`s on `/projects`, added `Blocked: <gate>` + `Download .patch` + `Download SBOM` + `← Back` nowrap in `OutputHeader.tsx`, added `Orchestrator / Unassigned` fallback in `CostPanel.tsx`, and rendered `ShellFooter` on `/_not-found`.
- **Live mutation, multimodal chat & brownfield benchmark sweep fixes (`shared_runtime/pii_guard.py`, `shared_runtime/mission_types.py`, `scripts/run_brownfield_benchmark.py`, `deploy/docker-compose.yaml`, `services/orchestrator/orchestrator/system_maintenance.py`, `services/orchestrator/orchestrator/llm_delegation/text.py`, `apps/mission-control/`):** Exempted multimodal `data:(image|application|text|audio|video)/...;base64,...` URIs from raw-key/network false-positive redaction in `pii_guard.py`, tightened `_SECRET_LIKE_PATTERN` in `llm_delegation/text.py` with a leading `(?<![A-Za-z0-9_-])` lookbehind so hyphenated identifiers such as `task-input-row` are not redacted, added `BUG_FIX`/`BUGFIX`/`FEATURE_ADD`/`MODERNIZATION` aliases to `MISSION_TYPE_ALIASES`, tightened `DRY_RUN` / `dry_run_reason` rejection in `run_brownfield_benchmark.py` (with `420s` default poll timeout and language fields preserved on errors), forwarded `ORCHESTRATOR_ADMIN_API_KEY` into `mission-control` / `EMBEDDED_SERVER_SECRETS` and `/api/gateway/v1/maintenance/*` plus added a writable temp fallback (`_resolve_writable_root`) in `system_maintenance.py` so `Export diagnostic bundle` returns `HTTP 200` even under read-only `/data`, and stopped `.contract-edit-field--grow` overlap in the `Edit Feature Contract` modal.

### Tier 2/3 Specialist Validation & 20/20 All-Language Equivalence (2026-12-10)

#### Added
- **Pinned Zig 0.13.0 & Mathics3 sandbox images (`deploy/sandbox-images/zig/`, `deploy/sandbox-images/mathematica/`, `deploy/docker-compose.yaml`, `Makefile`, `apps/mission-control/electron/factory-stack.ts`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `scripts/verify_sandbox_images.py`):** Replaced floating `euantorano/zig:master` (whose stdlib drifted) with SHA-256-pinned `thefactory/sandbox-zig:1` (Zig `0.13.0`), and wrapped `mathicsorg/mathics:latest` in `thefactory/sandbox-mathematica:1` with `chmod a+rX /home/ubuntu` so `mathics` imports cleanly under the hardened `--user=65534:65534` sandbox. Added Zig `0.13.0` and Mathics3 (`ReadList["/dev/stdin", String]`) codegen rules in `services/orchestrator/orchestrator/llm_delegation/prompts.py`.
- **Live Tier 2/3 specialist validation evidence (`docs/evidence/tier23_specialist_validation_20261210.json`, `tier23_specialist_rerun_20261210.json`, `tier23_specialist_rerun2_20261210.json`, `tier23_specialist_rerun3_20261210.json`):** Validated all 9 remaining languages (`r` `12/12`, `julia` `8/8`, `matlab` `7/7`, `cpp` `7/7`, `zig` `8/8`, `mathematica` `11/11`, `ocaml` `8/8`, `c` `7/7`, `haskell` `12/12`), completing **20/20** live specialist languages (`COMPLETE` + `contract_oracle` behavioural equivalence `passed`) and clearing all historical completion-blocked missions (`0` open `missions-completion-blocked` alerts).

#### Fixed
- **Native build-file & PascalCase test filtering + Tier 2/3 entrypoint scoring (`services/orchestrator/orchestrator/file_tree.py`, `llm_delegation/normalizers.py`, `mission_flow_v2/phases_build.py`):** Added `Makefile`, `CMakeLists.txt`, `meson.build`, `build.zig`, `build.zig.zon`, `dune`, `dune-project`, `package.yaml`, `stack.yaml`, `cabal.project`, `.cabal`, `.mk`, `.cmake`, and PascalCase `Test*` / `test/` bundle-item checks (`resolve_primary_filename`) plus C/C++, Haskell, OCaml, and `.wls` entrypoint scoring.
- **Multi-file C/C++/Haskell/OCaml runtime execution (`services/orchestrator/orchestrator/rqca_agent.py`):** Compiled and linked non-test sibling `.c` / `.cpp` files (`-I/workspace`), added `ghc -v0 -i/workspace` so Haskell compiler progress banners do not pollute CLI stdout, and compiled staged non-test `.ml`/`.mli` OCaml modules via `ocamlc -I /tmp/oc`.
- **C/C++ stdlib & self-declared local package filtering (`services/orchestrator/orchestrator/rqca_classification.py`, `equivalence_execution.py`):** Added `libc`, `stdc`, etc. to `_STDLIB_PREFIXES["c"]`/`"cpp"` and filtered local bundle package names declared in `.cabal`, `package.yaml`, `Cargo.toml`, `pyproject.toml`, and `package.json` (`strip_local_bundle_dependencies`).
- **Cross-file `_SECRET_PATTERNS` false positive (`services/orchestrator/orchestrator/security_compliance.py`):** Restricted secret pattern matches to single lines (`[^\r\n]`) and matching quotes so strings like `"Invalid integer token: " ++ token` never match across multi-file bundles.

### Tier 1 Specialist Equivalence Runners & Prompts (2026-12-09 — 11/11 Complete & Equivalence Passed)

#### Added
- **Live Tier 1 equivalence re-verification (`docs/evidence/tier1_specialist_rerun3_20261209.json`, `tier1_specialist_rerun4_20261209.json`, `tier1_specialist_rerun5_20261209.json`, `tier1_specialist_rerun6_20261209.json`):** Closed the final Scala, Kotlin, and TypeScript equivalence edge cases, bringing all 11 Tier 1 specialist languages (`python`, `javascript`, `typescript`, `ruby`, `php`, `rust`, `go`, `java`, `csharp`, `kotlin`, `scala`) to `COMPLETE` and `behavioural_status: passed` (`9/11` also passing Runtime QC unit tests; `rust` and `go` passing compiled build + contract-oracle equivalence).

#### Fixed
- **Scala 3 entrypoint detection, Kotlin test-dep filtering & TypeScript sibling staging (`services/orchestrator/orchestrator/equivalence_execution.py`):** Added `_resolve_scala_main_class` to resolve `package` + `object` / `@main def` names instead of assuming filename stem == main class (`scala` `7/7`), filtered `_unmet_dependencies` via `_split_test_dependencies` in `run_contract_equivalence` so test-only frameworks (`kotlin-test`) do not skip program equivalence, and staged safe relative sibling subdirectories with path-containment validation (`is_relative_to`).
- **Bare Kotlin/Scala stdlib names (`services/orchestrator/orchestrator/rqca_classification.py`):** Treated bare hyphenated `kotlin-stdlib*`, `scala-library*`, and `scala3-library*` alongside Maven coordinates as offline stdlib (`kotlin` `7/7`).
- **Entrypoint scoring over helper modules (`services/orchestrator/orchestrator/file_tree.py`, `mission_flow_v2/phases_build.py`):** Added `_entrypoint_score` in `primary_source_filename` so multi-file bundles pick executable CLI entrypoints (`sum_integers.ts`) over helper library modules (`sum.ts`).
- **TypeScript ESM & Deno/Vitest alignment (`services/orchestrator/orchestrator/rqca_agent.py`, `llm_delegation/prompts.py`, `llm_delegation/generators_artifacts.py`):** Added `--sloppy-imports` to TypeScript's Deno equivalence command, instructed TypeScript codegen to emit standard ESM with default imports and `process.exit(...)` (avoiding `TypeError: Cannot assign to property 'exitCode' of [object Module]`), and instructed Vitest generation never to `vi.spyOn` `node:fs` or call synchronous `fs.readFileSync(0)` without explicit input/reader injection (`typescript` `11/11`).

### Tier 1 Specialist Validation & Language Fixes (2026-12-09)

#### Added
- **Live Tier 1 specialist validation evidence (`docs/evidence/tier1_specialist_validation_20261209.json`, `tier1_specialist_rerun_20261209.json`, `tier1_specialist_rerun2_20261209.json`, `scripts/language_coverage_batch.py`):** Ran live `sum_integers` CLI + unit test missions across all 11 Tier 1 specialist languages (`python`, `javascript`, `typescript`, `ruby`, `php`, `rust`, `go`, `java`, `csharp`, `kotlin`, `scala`), adding `--languages`, structured block/failure reporting, `limit=200`, and `MISSION_COMPLETION_BLOCKED` settling to `language_coverage_batch.py`. Verified **11/11 `COMPLETE`** after two rounds of fixes and rebuilt/reinstalled desktop + container verification.
- **Refreshed Mission Control README screenshots (`docs/screenshots/01-home.png`–`16-mission-detail.png`):** Re-captured all 16 operator console views against the live desktop-managed stack showing delivered `sum_integers` missions, `ShellFooter`, and updated status badges.

#### Fixed
- **Primary source filename selection across single-shot and sliced codegen (`services/orchestrator/orchestrator/file_tree.py`, `llm_delegation/normalizers.py`, `mission_flow_v2/phases_build.py`):** Added `is_test_or_config_path` and `primary_source_filename` so multi-file bundles and multi-slice builds (where later slices write tests/configs) preserve the primary deliverable entrypoint rather than overwriting `filename` with a test or manifest path (fixed TypeScript, PHP, Ruby, and C# execution targets).
- **Security scan false positive (`services/orchestrator/orchestrator/security_compliance.py`):** Tightened `_SECRET_PATTERNS` so long numeric literals (e.g. `let huge_token = "99999999999999999999999999999";` in Rust) do not trigger `secret_pattern_scan` delivery blocks.
- **Kotlin & Scala Maven stdlib recognition (`services/orchestrator/orchestrator/rqca_classification.py`):** Recognized `org.jetbrains.kotlin:kotlin-stdlib*` and `org.scala-lang:scala{,3}-library*` as offline stdlib dependencies so Kotlin unit tests execute inside `thefactory/sandbox-test-kotlin:1`.
- **Test prompt & Go sandbox alignment (`services/orchestrator/orchestrator/llm_delegation/generators_artifacts.py`, `rqca_agent.py`):** Added Vitest ESM/`process.exit` guidance, Go/Ruby framework hints, no build-metadata disk assertions, and removed `go test` from `_DEFAULT_TEST_COMMAND_TEMPLATES` (exceeds hardened 64MB `/tmp` tmpfs without a pre-warmed `GOCACHE`) so Go validates via `go build` + contract-oracle equivalence (`12/12` passed).
- **Docker build fix (`apps/mission-control/Dockerfile`):** Removed the obsolete `COPY patches ./patches` step after `@lhci/cli` upgrade deleted `apps/mission-control/patches/`.

### Missions Live Progress, Shell Footer, RQCA Repair & Desktop Hardening (2026-12-09)

#### Added
- **Missions live "still working" indicator (`apps/mission-control/app/lib/mission-progress.ts`, `MissionProgressPanel.tsx`, `missions/page.tsx`, `missions/history/page.tsx`):** Added intra-phase estimated progress capped below the next milestone, pulsing live indicators, total elapsed time, time in phase, slow-phase warnings, and compact live elapsed badges on in-progress rows in Recent Missions and Mission History (static when terminal or completion-blocked).
- **App-wide shell footer (`apps/mission-control/app/components/shell-footer.tsx`, `app/(shell)/layout.tsx`):** Added a viewport-pinned footer displaying Mission Control version, runtime connection status, and quick links to Settings, Mission History, and Audit & Compliance.

#### Fixed
- **RQCA surgical repair no longer degrades partial browser repairs to `DRY_RUN` (`services/orchestrator/orchestrator/mission_flow_v2/phases_runtime.py`):** Partial repair replies (e.g., returning only `index.html`) now preserve `original_generated_output`'s primary `filename`, `dependencies`, `usage_example`, and `provisioning_manifest` and recompute `code_length_chars` before re-running runtime QC.
- **`GENERATED_OUTPUT_CREATED` length reporting (`services/orchestrator/orchestrator/mission_flow_v2/phases_build.py`):** Falls back to `len(generated_code or code)` when `code_length_chars` is unset.
- **NSIS uninstaller `route-cache` cleanup (`apps/mission-control/build/installer.nsh`):** Removes `resources\app.asar.unpacked\.next\standalone\.next\server\route-cache` on uninstall.

#### Security
- **Mission Control npm dependency remediation (`apps/mission-control/package.json`, `package-lock.json`):** Updated `overrides` for `cross-spawn` (`^7.1.2`), `minimatch` (`^11.0.8`), `tar` (`^8.0.0`), `ws` (`^8.23.2`), `@electron/asar` (`^4.3.4`), and `glob` (`^14.0.9`), upgraded `@lhci/cli` to `^0.17.0` (removing the obsolete `@lhci+utils+0.15.1.patch`), and brought `npm audit` and open Dependabot alerts to `0`.
- **Per-launch desktop auth secret (`apps/mission-control/electron/main.ts`, `electron/factory-stack.ts`, `app/lib/server/operator-session.ts`, `proxy.ts`):** Replaced the embedded server's blanket `OPERATOR_SESSION_BYPASS` with a per-launch random `MISSION_CONTROL_DESKTOP_TOKEN` attached by Electron's `webRequest` hook as `X-Desktop-Auth`, keeping the DNS-rebinding and CSRF origin guard in `proxy.ts` active.

### Runtime QC Foundations: Workspaces, Browser Smoke Gate, Spend Policy (2026-11-30)

#### Changed
- **Sliced builds always run in a mission workspace.** `workspace.ensure_mission_workspace` creates an empty git workspace for a greenfield mission; every slice commits into it (real `commit_sha` / `diff_stat`), and the delivered bundle is every slice's files. Later slices are still handed the earlier slices' files, since plain browser scripts have no imports for the context pack to follow.
- **Browser apps are gated by a deterministic smoke check, not model-written tests.** The node sandbox image ships `/opt/factory/browser-smoke`: it loads the bundle's page in jsdom with its local scripts inlined in document order, drives ~4 s of frames with clicks and keys, and fails on any uncaught error (with `file:line` stack traces), a missing local script, or a canvas never drawn on. For a JS/TS bundle with a page, a smoke failure fails runtime QC; when it passes, the generated tests still run but are recorded as `advisory_tests` and do not decide the verdict.
- **Cross-file consistency check** (`cross_file_check.py`) runs before anything executes on a browser bundle: missing `<script src>` files, calls whose name differs only in case from a definition (`gainXP` vs `gainXp`), and element ids looked up but defined nowhere. A finding fails runtime QC with the file and line, which goes to repair.
- **Failing generated tests are triaged before repair.** `triage_test_failure` asks whether the tests or the artifact are at fault; when the tests are, the Tester gets one corrected attempt with the failure as feedback and QC reruns, instead of repairing correct code against wrong tests.
- **Spend cap is 4x the likely quote**, and the quote scales with the number of deliverable files (calibrated on Dungeon Chomp: 7 files, $0.29-$0.44 actual, was quoted $0.056). The SOW has a choice **"If spend passes the cap: Stop and ask me / Keep going"** (`feature_contract.on_spend_cap`); "keep going" records `over_cap_continue` and does not stop the mission.
- **An exhausted provider account is named, not retried.** A 429 whose body says the account is out of money (a spend cap, `insufficient_quota`, no credit) is not retried, opens that provider's circuit for 15 minutes at once, and a mission whose codegen then fails says so in its failure reason and hint. Ordinary rate-limit 429s are unchanged.

### Sandbox DOM for Browser-Code Tests (2026-11-30)

#### Fixed
- The JavaScript/TypeScript sandbox image (`thefactory/sandbox-test-node:1`) now vendors **jsdom 29.1.1** (the newest release supporting the image's Node 20) from the committed lockfile; new transitive packages were resolved with `npm install --package-lock-only --before=2026-11-15` so none is under two weeks old.
- `run-tests` runs a test in vitest's `jsdom` environment when it touches `document`, `window`, `localStorage`, `sessionStorage`, `HTMLElement` or `requestAnimationFrame`; other tests stay in `node`. A per-file `@vitest-environment` docblock still wins.
- The Tester is told the DOM is real and not to hand-write `document`/`window` stubs (only `getContext` for canvas, which jsdom lacks). Dungeon Chomp's 8 tests had all failed inside an incomplete stub (`card.style.setProperty is not a function`).
- **Sliced greenfield missions keep every slice's files.** Without a bound workspace, `generated_output` was the last slice's reply only, so Dungeon Chomp delivered `js/game.js` + `README.md` and lost `index.html`, `styles.css` and three scripts. All slice files are now merged into `generated_code` / `files`.
- Runtime QC picks the bundle's primary file by codegen's flattened filename too (`js/game.js` → `js_game.js`), so a multi-file bundle no longer promotes its first file to the artifact under test.
- The Tester sees the whole bundle (up to 40,000 chars per file, 120,000 total; was the first 8,000 chars) under the names the sandbox stages, is told to load those real files, and its test code is kept up to 48,000 chars (was 10,000, which cut Dungeon Chomp's tests mid-statement so vite could not parse them). Over-long test code is flagged `test_code_truncated`.
- Later slices of a greenfield mission are shown the files earlier slices wrote (bounded: 20,000 chars per file, 90,000 total). Without them slice 3 guessed slice 2's interface (`game.js` called `hero.gainXP()`, `entities.js` defined `gainXp()`).
- Runtime QC also stages bundle files that live in a subdirectory at their real relative path (`js/config.js`), alongside the existing flat copies; only plain relative segments are accepted.
- The Tester is told jsdom has already fired `DOMContentLoaded`/`load`, and to re-dispatch them (`bubbles: true`) after evaluating page scripts — the game's `window` listener never ran, so every game-object test saw `undefined`.
- Runtime QC self-repair of a multi-file artifact asks for only the files it changes (they are merged file by file) and sees up to 120,000 chars of the bundle (was 32,000). A whole-tree repair reply hit the 32,768-token cap and the repair produced nothing.

### Code Generation Timeouts (2026-11-25)

#### Fixed
- Specialist codegen uses `LLM_CODEGEN_TIMEOUT_SECONDS` (default 600 s) instead of the 180 s provider timeout; read timeouts are not retried and LLM network errors are logged with their exception type.
- Gemini codegen requests `maxOutputTokens` (`LLM_CODEGEN_MAX_OUTPUT_TOKENS`, 65536) with `LLM_CODEGEN_THINKING_LEVEL` (`medium`); a 4-file slice had stopped at `MAX_TOKENS` mid-JSON. Multi-file slices that come back empty are retried one file per reply.
- The codegen prompt honours the active slice (it asked every slice for the whole SOW tree, twice) and requests each file once; truncated codegen replies (`CONTINUATION`/`MAX_TOKENS`, the model caps one reply at 32,768 tokens) are continued and joined; truncation no longer opens the provider circuit breaker.
- A slice whose codegen returns no files stops with `NO_OUTPUT` instead of being recorded as verified.
- Empty codegen fails the mission immediately with `MISSION_FAILED` and `failure_reason`, instead of running audits on nothing and parking it behind a completion block.
- The specialist planner receives the feature and mission contracts (it previously saw only the prompt).
- Home shows the reason a mission failed.
- The Tester is told which test framework the sandbox runner executes (Vitest for JavaScript/TypeScript, pytest, JUnit 5, xUnit, ...); it had written Jest tests that all failed under the Vitest runner. The fallback JS test framework is `vitest`.

### Mission Control Review Fixes & PM Chat Timeout (2026-11-23)

#### Fixed
- PM chat no longer falls back on slow SOWs: browser/Next/gateway timeouts raised above Gemini's 180 s, no silent Builder substitution, unparseable Gemini replies are logged.
- Spend-cap completion blocks are recorded as `gate: spend_cap`, not as runtime-QC failures.
- `main.py` re-exports `heartbeat_service`'s heartbeat functions instead of running stale copies; synthesized agents ignore completion-blocked and Knowledge Lake missions.
- Operations summary/alerts exclude internal Knowledge Lake missions; the blocked alert lists its missions and a real first-seen time.
- Database diagnostics use exact row counts below 200k rows.
- Desktop: mission output lives in `%APPDATA%`, and the embedded server keeps a stable port across launches.
- Mission Control: blocked missions shown as Blocked with the reason; readable mission titles and search; fixed History filters; 1024 px layout; real Performance metrics; live Settings values; Prune confirmation; Builder and LogicNodes removed from the sidebar.

#### Added
- Chat shows a live PM progress indicator (elapsed timer, typical stage, estimated progress bar, slow-draft notice) so a 30–60 s Statement of Work no longer looks like a hang.
- `orchestrator/mission_attention.py`, `app/lib/mission-status.ts`, `app/lib/mission-performance.ts`, `app/lib/pm-progress.ts`.
- `blocked_mission_ids` and `knowledge_embedding_provider` in `/v1/operations/summary`; `mission_ids` on the blocked alert; `mission_backlog.blocked` in the agents snapshot (all additive).

### Full App Review Remediation & Mission Control Localhost Guard (2026-11-23)

#### Security
- **Mission Control DNS-rebinding / CSRF guard (`apps/mission-control/proxy.ts`, `app/lib/server/request-origin-guard.ts`)**: While `OPERATOR_SESSION_BYPASS=true`, requests whose `Host` is not loopback are refused with `421` (`MISSION_CONTROL_ALLOWED_HOSTS` adds names); requests marked `cross-site`/`same-site` by Fetch Metadata, or unsafe methods with a foreign `Origin`, are refused with `403`. Previously any web page could read mission data via DNS rebinding and POST to `/api/vault` on the desktop embedded server and `127.0.0.1:3100`.
- **`research.fetch` pinned to the validated IP for HTTPS too (`orchestrator/agent_tools.py`)**: custom httpcore network backend dials the validated address while keeping SNI/certificate checks on the hostname; DNS failure fails closed; all non-global ranges rejected.

#### Added
- `MISSION_CONTROL_ALLOWED_HOSTS` (`.env.example`, `deploy/docker-compose.yaml`).
- `apps/mission-control/app/lib/language-maturity.generated.json`, written and `--check`ed by `scripts/generate_language_maturity.py`.

#### Fixed
- Blank `MISSION_CONTROL_ADMIN_KEY` / `MISSION_CONTROL_SESSION_SECRET` now fall back to `VAULT_ADMIN_KEY` (`??` -> `||`).
- Language maturity badge reads the generated matrix: unknown languages show no badge and regex-backed languages are no longer labelled AST.
- Sliced codegen receives AIM and Knowledge Lake context and names header-less output by language instead of `inline_source.txt`.
- `test_sow_document_unit.py` follows the `_prepare_specialist_plan` split (red `main` CI).
- Restored comments/docstrings lost in the 2026-11-16 module extractions; clarified `storage_core.py` / `llm_delegation/config.py` log messages and closed the unscheduled cost-ledger coroutine.

### Architecture Modularization, Observability & Dev-Tooling Hardening (2026-11-16)

#### Added
- **PM Studio Language Maturity Badge & Agent Harness Panel (`apps/mission-control/`)**: Added `languageMaturityTier` aligned with `docs/LANGUAGE_MATURITY.md` (Tier 1/2/3 badges in `ChatSowSection.tsx`) and `AgentHarnessPanel` in `/missions/detail` surfacing multi-turn tool runs, modified files, PM escalations, and `ask.user` questions.
- **Windows Desktop CI Job (`.github/workflows/ci.yml`)**: Added `windows-desktop` job on `windows-latest` running Mission Control lint/tests, `npm run electron:build`, and Windows workspace/vault pytest checks.

#### Changed
- **Backend & UI Modularization**: Extracted [`api_gateway/schemas.py`](services/api-gateway/api_gateway/schemas.py), [`api_gateway/security_scans.py`](services/api-gateway/api_gateway/security_scans.py), and [`api_gateway/stream_helpers.py`](services/api-gateway/api_gateway/stream_helpers.py) from `api_gateway/main.py`; extracted [`rqca_classification.py`](services/orchestrator/orchestrator/rqca_classification.py) from `rqca_agent.py`; extracted [`routes/internal_helpers.py`](services/orchestrator/orchestrator/routes/internal_helpers.py) and [`routes/internal_logicnodes.py`](services/orchestrator/orchestrator/routes/internal_logicnodes.py) from `routes/internal.py`; extracted [`pod_worker/logicnode_helpers.py`](services/pod-worker/pod_worker/logicnode_helpers.py) from `pod_worker/main.py`; decomposed `_prepare_specialist_plan` in `phases_build.py`; extracted [`model-options.ts`](apps/mission-control/app/(shell)/settings/model-options.ts) from `settings/page.tsx`; and moved `groupChatSessions` into [`chat-helpers.ts`](apps/mission-control/app/(shell)/chat/chat-helpers.ts).
- **Documentation, CI & Installer (`AGENTS.md`, `conftest.py`, `requirements-dev.txt`, `scripts/check_env.py`, `.github/workflows/ci.yml`, `installer.nsh`)**: Reconciled `AGENTS.md` §5/§6 (`GATEWAY_ADMIN_BYPASS=false` default and `UPG-22` envelope priority resolution), disabled background OpenTelemetry OTLP export during unit tests in `conftest.py`, enabled `pytest -n auto` (`pytest-xdist==3.8.0`) in CI, added `--check-deps` to `scripts/check_env.py`, and cleaned up orphaned all-users uninstall registry keys in `installer.nsh`.

#### Fixed
- **SSRF, XML, Rate-Limit, Logging & Compose Hardening**: Pinned resolved public IPs for HTTP `research.fetch` in `agent_tools.py` with unified `_is_non_public_ip` checks; switched JUnit XML parsing in `baseline_verification.py` to `defusedxml.ElementTree`; made `_check_rate_limit` atomic via Redis pipelines (`INCR` + `EXPIRE NX`); replaced silent `except Exception: pass` blocks in `storage_core.py`, `agent_harness.py`, `heartbeat_service.py`, `llm_delegation/config.py`, and `api_gateway/main.py` with structured `debug` logging; and routed `promtail` through `monitoring-docker-proxy` (`tecnativa/docker-socket-proxy:0.1.1`) in `deploy/docker-compose.monitoring.yaml`.

### Full-Stack Code Review, Security Hardening & Bug Remediation (2026-11-16)

#### Fixed
- **API Gateway Auth, SSRF & Header Hygiene (`services/api-gateway/api_gateway/main.py`, `routers/missions.py`, `routers/operations.py`)**: Enforced `enforce_oidc_regardless_of_operator_flag=True` on `/v1/stream/state`, switched `POST /v1/sows`, `POST /v1/pm/feature-contract`, and `POST /v1/operations/alerts/{alert_id}/state` to `_require_mutation_access`, added `_validate_path_identifier` across gateway path parameters, moved Gemini key transmission in `_gemini_builder_preview` from `?key=` query params to `x-goog-api-key` headers, preserved upstream `4xx` status codes in internal proxies, cleaned up `vault_key(mission_id)` on failed non-idempotent creates, prevented idempotency replays from clobbering existing vaults, shortened `processing` idempotency TTL, and wired internal mTLS verification consistently in `update_mission_state`.
- **Shared Runtime, Pod Worker & Protocol Bus Reliability (`shared_runtime/atomic_io.py`, `pod_worker/{main,refined_ir,toolchains}.py`, `protocol_bus/mcp_server.py`)**: Added cross-process advisory `file_lock` (`msvcrt.locking` on Windows, `fcntl.flock` on POSIX) around `update_catalog_index` plus subprocess timeout on git lookup; enforced `_safe_temp_filename` containment and `TOOLCHAIN_TIMEOUT_SECONDS` in `toolchains.py`; added `xautoclaim` pending-entry recovery (`_reclaim_pending_entries`) and production service-key guards in `pod-worker`; and added `_require_mcp_api_key` (`401`/`403`) on `/send`, `/dlq`, and `/lane-stats`, bounded `REPLAY_TTL_SECONDS`, and pipelined multi-recipient Redis stream writes in `protocol-bus-mcp`.
- **Orchestrator Sandbox, Async Bugs & Windows Workspace Cleanup (`orchestrator/{sandbox_exec,rqca_agent,sliced_execution,workspace,workspace_indexer,context_pack,runtime,main}.py`, `routes/{missions,operations}.py`, `mission_flow_v2/phases_{build,runtime}.py`)**: Enforced `validate_docker_bin` across sandbox helpers, routed RQCA multi-container compose execution through `run_compose_in_sandbox` (blocking remote bypass when `SANDBOX_EXECUTOR_URL` is configured), and hardened `_build_rqca_compose_yml` (`user: "65534:65534"`, `pids_limit: 64`, `memswap_limit`, bounded `tmpfs`, `internal: true` network). Fixed `asyncio.to_thread` misuse on async `evaluate_preservation_gate`, normalized `parse_file_bundle` list results in sliced/build flows, preserved `"content"` in repaired output bundles, made `create_mission` fail closed (`503`) if vault storage is unavailable, offloaded synchronous Jaeger probes and workspace lookup from async loops, batched Knowledge Lake mirroring, logged unhandled lifecycle task exceptions safely, and added `_rmtree_force` + incomplete `.git` guards in `workspace.py`.
- **Mission Control Security, Workspace Header Sync & Electron Hardening (`apps/mission-control/`)**: Fixed orchestrator auth header mismatch (`x-internal-api-key` -> `x-api-key`) in `api/repo/import` and `api/repo/review`; guarded proxy SSRF/traversal/JSON errors in `api/gateway/[...path]`; hardened `branchLooksValid` in `api/repo/shared.ts` and size-guarded inline base64 archive sync; added [request-validation.ts](apps/mission-control/app/lib/server/request-validation.ts) across API routes; moved Gemini preflight key to `x-goog-api-key` with secret redaction and restricted `VAULT_DATA_FILE` permissions (`0o600` / `0o700` dir) in `vault.ts`; replaced `cmd.exe /c code` shell interpolation with direct `Code.exe` binary resolution (`shell: false`) in `api/local/open-vscode`; restricted `SHELL_OPEN_ARTIFACT_DIR` IPC containment in `electron/main.ts`; added Chromium CSP & security headers (`layout.tsx`, `next.config.mjs`); lazy-loaded `CommandPalette`; sanitized error boundaries; bounded chat attachment sizes & compacted `localStorage` sessions; removed unsafe `as unknown as Record<string, unknown>` casts; and upgraded `next` from `16.4.3` to `16.4.6` (`GHSA-mfr8-8qww-v76h`, `npm audit --audit-level=moderate`: `0 vulnerabilities`).
- **Docker Images & Windows Installer Refresh**: Rebuilt updated service Docker images (`orchestrator`, `api-gateway`, `pod-worker`, `protocol-bus-mcp`, `mission-control` tagged `:v0.1.0` and `:latest`) and rebuilt/reinstalled `theFactory-MissionControl-Setup-0.1.0.exe` per-user while preserving `%APPDATA%\theFactory Mission Control\backend.env` and factory volumes.

### Engineering & Security Review Remediation (`F1`–`F11`, 2026-11-13)

#### Fixed
- **Orchestrator Export Authentication & SBOM Signing (`services/orchestrator/orchestrator/routes/missions.py`, `deploy_exporter.py`, `requirements.txt`, `shared_runtime/crypto_signing.py`)**: Protected `/missions/{mission_id}/export/patch` and `/missions/{mission_id}/export/sbom` with `INTERNAL_AUTH_DEP` and handled Pydantic `MissionRecord` access (`F1`). Replaced the hardcoded HMAC secret fallback in `generate_cyclonedx_sbom` with ECDSA P-256 keystore signing (`crypto_signing.sign_payload` / `ECDSA-P256-SHA256`) backed by `cryptography==50.0.2`, failing closed when unavailable (`F2`), and added a writable tempdir fallback in `_keystore_path()` (`<tempdir>/thefactory-secrets/artifact-signing-key.pem`) when `/app/secrets` is read-only inside hardened containers or on Windows (`6fe77d2`). Verified live with `mission-5b6e6a8e-7de9-4bc5-874e-cc72bf4720d2` (`VERIFIED`, `ECDSA-P256-SHA256` SBOM signature, and HTTP `401` on direct unauthenticated `:8101` export requests).
- **Sandbox Timeout Cleanup & Image-Tag Cache Wording (`sandbox_exec.py`, `sandbox_runner.py`)**: Named spawned containers `--name=sbx-<id>` and executed `docker kill` + `rm -f` on timeout (`F3`). Documented `/internal/sandbox/warm-pool` and `warm_pool_hit` accurately as an in-process local image-tag cache (`mode="image_tag_cache"`) rather than persistent warm containers (`F7`).
- **Anthropic Codegen Budget & Gateway RBAC Hardening (`providers.py`, `generators.py`, `api_gateway/main.py`, `api_gateway/routers/missions.py`)**: Promoted `ANTHROPIC_MODEL` default to `claude-opus-5-5` (preserving `claude-ops-5.5` and `claude-opus.5.5` compatibility aliases) and passed `max_tokens=16384` for `generate_code_from_contract` (`F4`). Enforced `mutate` role on `POST /v1/missions` and `POST /v1/builder/preview`, `admin` role on `POST /v1/maintenance/diagnostics` and `/v1/maintenance/backup`, and rejected `OIDC_ENFORCE_OPERATOR_ROUTES=false` in production `hybrid`/`oidc` modes (`F5`). Fixed `/v1/missions/{id}/knowledge-graph` list response typing and decoupled extended data-plane integration assertions (`F11`).
- **Heartbeat Honesty, Self-Repair Guard & Workspace Hygiene (`heartbeat_service.py`, `routes/operations.py`, `agents/page.tsx`, `rqca_repair.py`, `phases_runtime.py`, `sow_store.py`, `phases_build.py`)**: Marked `synthesized_heartbeat` agents with `live_health_probe=False`, `latency_ms=None`, `rss_bytes=None`, and UI label `"Synthesized"` (`F6`). Prevented `merge_repaired_files` from overwriting existing test files and rolled back `generated_output`/`execution` when self-repair ends non-`PASS` (`F8`). Fixed UTF-8 mojibake and subjective self-scores in active documentation (`F9`), moved `test-keys/keys.txt` to `%APPDATA%`, cleaned backup test sidecars, and guarded `_sow_root` / `_write_artifact_to_disk` against mock settings (`F10`).

### Next-Generation Model Fleet Upgrade, Desktop App Auto-Refresh & OpenTelemetry Security Hardening (2026-11-13)

#### Changed
- **Default 41-Agent Model Fleet Upgrade (`gemini-4-argon`, `gpt-6.1-terrea`, `claude-opus-5-5`)**: Promoted **Gemini 4 Argon** (`gemini-4-argon`), **ChatGPT 6.1 Terrea** (`gpt-6.1-terrea`), and **Claude Opus 5.5** (`claude-opus-5-5`, with backward-compatible aliases `claude-ops-5.5` and `claude-opus.5.5`) across all 41 agents, `services/orchestrator`, `services/api-gateway` allowlists, `llm_cost_ledger.py` pricing, `.env`/`.env.example`, `deploy/docker-compose.yaml`, `docs/evidence/agent_model_inventory_latest.json`, and Mission Control Vault & Settings UI (`vault.ts`, `settings/page.tsx`, `vault.preflight.test.ts`).
- **Desktop Installer & Automatic `backend.env` Model Refresh (`apps/mission-control/electron/`)**: Added `releaseModelDefaults(templatePath)` in `env-generator.ts` wired into `ensureBackendConfigured()` in `main.ts` so upgrades refresh `GEMINI_MODEL`, `OPENAI_MODEL`, `ANTHROPIC_MODEL`, and `GEMINI_TIMEOUT_SECONDS` (`180`) from the bundled `.env.example` without overwriting existing operator secrets or API keys; rebuilt and validated `theFactory-MissionControl-Setup-0.1.0.exe`.

#### Fixed
- **PostgreSQL JSONB NUL-Byte Sanitization & Synthetic Malformed Fixtures (`testdata_agent.py`, `storage_missions.py`, `storage_artifacts.py`)**: Replaced literal `\x00` bytes in `AGENT-40-TESTDATA` `malformed_adversarial` fixture strings (`testdata_agent.py`) and sanitized `\u0000` escape sequences across Postgres JSONB serialization paths (`_mission_upsert_params`, `update_mission_metadata`, `update_mission_metadata_locked`, `upsert_audit_report`, `upsert_approval`, `insert_build_artifact`, `insert_testdata_manifest`, `insert_runtime_qc_report`) to prevent `psycopg.errors.UntranslatableCharacter` failures during runtime QC persistence.
- **OpenTelemetry Security Advisory (`CVE-2026-126360`)**: Upgraded `opentelemetry-api`, `opentelemetry-sdk`, and `opentelemetry-exporter-otlp` to `1.45.2` and `opentelemetry-instrumentation-fastapi`/`opentelemetry-instrumentation-httpx` to `0.66b2` in `services/api-gateway/requirements.txt` and `services/orchestrator/requirements.txt`, restoring a green `Security Checks` (`pip-audit`) run on `main`.
- **Electron Startup & Setup Wizard CSP**: Updated Content-Security-Policy in `apps/mission-control/electron/starting.html` and `setup-wizard.html` (`script-src 'self' 'unsafe-inline'`) so inline IPC status/wizard scripts execute cleanly under Chromium.

### 8-Phase Master Review & Upgrade Plan: Architecture, PM Studio, Multi-File IDE & Polyglot Verification (2026-11-07)

#### Added
- **Phase 1 — Out-of-Band Vault Transit & Multi-Format Artifact/Evidence Routes**: Promoted `mission_vault.py` to `shared_runtime/mission_vault.py` (`split_vault`, `store_vault`, `load_vault`, `strip_vault`, `scrub_intake_payload_raw`). `POST /v1/missions` on `api-gateway` now extracts `metadata.vault` directly into `mission-vault:<mission_id>` (72h TTL) before idempotency hashing, Postgres persistence, or `INTAKE_STREAM` publishing. Added `GET /missions/{mission_id}/artifact?format=json|raw|zip` (packaging `## FILE` bundles into downloadable `.zip` archives with `manifest.json`) and connected all 8 `/v1/missions/{id}/...` evidence proxy routes.
- **Phase 2 — Conversational PM Agent (`AGENT-01-PM`) & Loss-Free SOW-to-Codegen Pipeline**: Added `conversational_reply` and `clarifying_questions_structured` (`{id, question, recommended_default, options, impact}`) to `feature_contract.v1`, raised per-attachment reference document cap from 2,000 to 12,000 characters, restricted regex clarification heuristics to Turn-1 discovery, and carried full `functional_requirements`, `non_functional_requirements`, `deliverables`, `out_of_scope`, `acceptance_criteria`, and `specialist_plan` into `_build_codegen_prompt`.
- **Phase 3 — Fast-Path SOW Routing & Verification/Support Ring Upgrades**: Added `_can_use_sow_fast_path` to short-circuit `generate_pod_manager_delegation` when an approved SOW locks a single known target language on `BUILD_NEW`; upgraded `AGENT-40-TESTDATA` (`_synthesize_contract_inputs`) to synthesize 4 structured test categories (`nominal`, `boundary`, `empty_null`, `malformed_adversarial`); added vacuous-assertion detection (`_has_meaningful_assertions`) in `AGENT-10-TESTER`; and added `_check_deliverable_completeness` in `security_compliance.py`.
- **Phase 4 — Surgical File-Level Self-Repair & Multi-Turn Runtime QC**: Created `services/orchestrator/orchestrator/rqca_repair.py` (`extract_failing_files`, `build_surgical_repair_context`, `merge_repaired_files`, `is_duplicate_error_signature`) and upgraded `_prepare_runtime_qc` to execute bounded multi-turn self-repair (`runtime_qc_max_repair_attempts`, default 2) with duplicate error signature circuit breaking.
- **Phase 5 — Split-Screen PM Studio, Interactive Clarification Pills & Full SOW Editor**: Upgraded `/chat` (`chat/page.tsx`, `globals.css`) into a responsive 2-column desktop studio (`.chat-studio-grid`), added clickable option pills and custom answer inputs in `ChatClarificationPanel.tsx`, expanded the SOW Edit Modal in `ChatSowSection.tsx` to edit all SOW arrays, and pinned `"minimatch": "^11.0.1"` in `apps/mission-control/package.json` (`0` open Dependabot alerts).
- **Phase 6 — Multi-File IDE Workspace & File-Tab Diff Viewer**: Created `apps/mission-control/app/lib/file-tree.ts` (`parseMultiFileBundle` & `computeLineDiff`) and upgraded `/missions/output` and `GeneratedOutputPanel.tsx` with multi-file tree navigation, file tabs, **Code / Diff vs Source** toggle, and `.zip` archive download.
- **Phase 7 — Mission Detail Taming, Terminal-State Stream Stop & Navigation Cleanup**: Automatically closed SSE/polling timers on `COMPLETE`/`FAILED` in `missions/detail/page.tsx`, replaced the blocking `Pause Monitor` confirmation modal with an instant toggle, added `.phase-elapsed-badge` on the active Phase Stepper step, promoted `RuntimeQcPanel` & `EquivalenceReportPanel` to the top of the Artifacts tab with `.skipped-stages-drawer`, and added longest-prefix active-path matching (`isNavItemActive`) in `navigation.ts`.
- **Phase 8 — Polyglot Behavioral Equivalence, `tree-sitter` AST & Signed SBOM/Patch Export**: Expanded `CALL_LANGUAGES` (`contract_oracle.py`) and `SUPPORTED_LANGUAGES` (`equivalence_execution.py`) to `{"python", "javascript", "typescript"}`; created `services/pod-worker/pod_worker/treesitter_extractor.py` (`extract_treesitter_ast`, `extract_treesitter_symbols`, `strip_comments_preserving_lines`); and added `generate_unified_patch_bundle` and `generate_cyclonedx_sbom` in `deploy_exporter.py` exposed at `/v1/missions/{mission_id}/export/patch` and `/v1/missions/{mission_id}/export/sbom`.

### PM Agent Delegation Fixes, SOW Clarity, Dependency Hardening & Desktop Packaging (2026-11-01)

#### Fixed
- **PM Agent Prompt & Response Truncation**: Raised prompt sanitization character limit from 1,200 to 12,000 and context JSON from 5,000 to 16,000 chars in `prompts.py`; expanded summary length to 4,000 chars, individual functional requirements and acceptance criteria to 1,000 chars in `normalizers.py` and `fallbacks.py`; preserved newlines in `text.py`.
- **False-Positive Role Override Detection**: Tuned `ROLE_OVERRIDE` regex pattern in `shared_runtime/prompt_guard.py` to prevent legitimate prompts (e.g. 'Act as the PM', 'ghosts act as hunters') from triggering adversarial prompt injection flags and degrading to stub contracts.
- **Mission Control SOW Visibility During Clarification**: Preserved Statement of Work visibility in `chat/page.tsx` during clarification steps by maintaining state instead of resetting to `null`; updated `ChatSowSection.tsx` to render complete lists for Deliverables, Acceptance Criteria, Functional Requirements, Assumptions, and Risks.
- **Dependency Security Alerts**: Upgraded `pypdf` from `6.21.2` to `6.21.4` in `services/orchestrator/requirements.txt`, resolving CVE-2026-119203 through CVE-2026-119209.

#### Added
- **GitHub README Expansion**: Restored detailed architectural documentation, removed subjective internal scores, and added 14 annotated interface screenshots illustrating the end-to-end user workflow.
- **Desktop Application Packaging**: Built and signed `theFactory-MissionControl-Setup-0.1.0.exe` and reinstalled into `%LOCALAPPDATA%\Programs\theFactory Mission Control`.

### Enterprise Roadmap Phase 7: Sandbox Build Optimization & Image-Tag Cache (2026-10-29)

#### Added
- **Image-Tag Cache & Latency Telemetry**: Added locally verified image-tag cache tracking (`_PRESENT_IMAGES`), `duration_ms` profiling, and `warm_pool_hit` flags to `SandboxResult` and payload in `services/orchestrator/orchestrator/sandbox_exec.py` and `services/orchestrator/orchestrator/sandbox_runner.py`.
- **Sandbox Runner Cache Inspection**: Implemented `get_warm_pool_status()` (`mode="image_tag_cache"`) and HTTP endpoint `GET /internal/sandbox/warm-pool` in `sandbox_runner.py` for monitoring cached local image tags and runner readiness.
- **Runner Unit Verification**: Added runner unit coverage for cache status and payload forwarding in `tests/services/test_sandbox_remote_unit.py`.

### Enterprise Roadmap Phase 6: Dynamic Deployment Topology Orchestrator (2026-10-29)

#### Added
- **Dynamic Topology Orchestration CLI**: Created `scripts/manage_topology.py` enabling one-command switching between `condensed` (shared pod workers, lightweight) and `dedicated` (41 isolated containers) topologies (`--mode [condensed|dedicated]`, `--status`, `--dry-run`), synchronizing `.env` (`AGENT_AUTOFILL_NON_POD_HEARTBEATS`) and preventing desynchronization incidents without touching persistent data volumes.
- **Mission Control Topology Configuration UX**: Added an Agent Deployment Topology Mode selector to Section 1 ("Runtime Preferences") in `apps/mission-control/app/(shell)/settings/page.tsx`, allowing operators to configure condensed or dedicated runtime topology directly from the UI.
- **Topology Orchestration Test Suite**: Added `tests/scripts/test_manage_topology.py` (6 passed in 0.12s) testing topology status queries, dry-run mutations, and environment variable synchronizations.

### Enterprise Roadmap Phase 5: Zero-Trust Multi-Tenant OIDC & Gateway Hardening (2026-10-29)

#### Added
- **Strict OIDC Claim Enforcement**: Added `services/api-gateway/api_gateway/middleware.py` with `validate_strict_oidc_claims()` strictly validating standard RFC 7519 / NIST SP 800-218 claims (`sub`, `iss`, `aud`, multi-tenant `tenant_id`/`tid`, and roles across Keycloak `realm_access`, Azure AD `groups`, and OAuth `scope`).
- **Inter-Service Mutual TLS (mTLS) Mesh**: Implemented `build_mtls_ssl_context()` and `_create_internal_client()` in `api-gateway`, enabling mutual certificate verification when communicating between internal services (`INTERNAL_MTLS_ENABLED=true`).
- **Enterprise Configuration Template**: Added `.env.enterprise.example` documenting hardened production configurations for Keycloak, Okta, and Azure AD alongside internal mTLS cert paths.
- **Dedicated Auth Modes Verification Suite**: Created `tests/services/test_auth_modes.py` (8 tests passing in 0.83s) validating token rejections for missing subjects, issuer/audience mismatches, cross-tenant isolation, and certificate errors.

### Enterprise Roadmap Phase 4: Desktop Local Image Cache & Real-Time Throughput UX (2026-10-29)

#### Added
- **Local Pre-Cached Container Image Detection**: Added `localImageCandidates()` to `apps/mission-control/electron/factory-stack.ts` and integrated into `ensureImages()` in `main.ts`, automatically detecting locally built or tagged images in Docker Desktop and skipping redundant multi-gigabyte downloads.
- **Real-Time Throughput & Byte Progress UX**: Added `parsePullProgress()`, `formatBytes()`, and `formatThroughput()` to calculate and stream instantaneous MB/s download speed and byte progress to `starting.html` and `starting-preload.ts`.
- **Standalone Image Preload CLI Tool**: Created `scripts/preload_desktop_images.py` with `--check`, `--dry-run`, `--registry`, and `--tag` support, scanning local Docker cache, reporting cached vs missing images, and downloading/retagging them ahead of time.
- **Comprehensive Unit Tests**: Added 5 new tests in `apps/mission-control/electron/factory-stack.test.ts` (23 passed) and 8 tests in `tests/scripts/test_preload_desktop_images.py` (8 passed in 0.12s).

### Enterprise Roadmap Phase 3: Dynamic Live Health Probes & Resource Telemetry for All 41 Agents (2026-10-29)

#### Added
- **Dynamic Live Health Probes & RSS Measurement**: Implemented `probe_agent_health(agent)` and cross-platform native `get_process_rss_bytes()` (Windows via `ctypes.windll.psapi` / Linux & macOS via `resource`) in `services/orchestrator/orchestrator/heartbeat_service.py`, verifying contract integrity and measuring process memory and round-trip probe latency.
- **Agent Telemetry Stream Propagation**: Emitted telemetry fields across Redis streams via `_emit_agent_telemetry_event` and `_build_non_pod_heartbeat_payloads` (real `shared_worker` probes report `live_health_probe=True`, while `synthesized_heartbeat` agents report `live_health_probe=False` with `None` metrics).
- **Unified Operations Endpoint**: Updated `_build_operations_agents_snapshot` in `services/orchestrator/orchestrator/routes/operations.py` to annotate all 41 agents with live health status, latency, and RSS memory usage; deduplicated orchestrator routes to reference the single canonical implementation.
- **Shared Runtime Path Registration**: Registered `shared_runtime` in root `conftest.py` so that all microservices and tests cleanly resolve `thefactory_common` without path collisions.
- **Comprehensive Agent Telemetry & Heartbeat Test Suites**: Added `test_all_41_agents_live_health_probes_and_telemetry` to `tests/services/test_all_41_agents_functional.py` and 5 unit tests to `tests/services/test_orchestrator_main_helpers_unit.py` (67 passed in 5.88s), pushing heartbeat service module coverage to 86.8%.

### Enterprise Roadmap Phase 2: W3C Distributed Tracing across Redis Protocol Envelopes (2026-10-29)

#### Added
- **W3C Distributed Tracing in Protocol Envelopes**: Extended `schemas/event.envelope.schema.json` with W3C `traceparent` and `tracestate` properties, enabling end-to-end trace propagation across asynchronous Redis stream events.
- **Shared Tracing Context Engine**: Added `shared_runtime/thefactory_common/tracing.py` with `inject_w3c_trace_context()`, `extract_w3c_trace_context()`, `inject_envelope_trace_context()`, and `extract_envelope_trace_context()`.
- **Protocol Bus & Gateway Trace Injection**: Updated `EventEnvelope`, `MessageEnvelope`, and `SendMessageRequest` in `services/protocol-bus-mcp/protocol_bus/mcp_server.py` and `_build_envelope` in `services/api-gateway/api_gateway/main.py` to accept, validate, and inject trace headers.
- **Orchestrator Remote Span Continuation**: Enhanced `services/orchestrator/orchestrator/tracing.py` with `trace_from_carrier()` context manager to start child spans linked directly to remote upstream parents extracted from Redis messages.
- **Comprehensive Tracing Test Suite**: Created `tests/services/test_distributed_tracing.py` (12 tests passing in 1.04s, 83.9% line coverage) validating traceparent injection, remote parent span linking, and envelope contract synchronization.

### Enterprise Roadmap Phase 1: Reciprocal Rank Fusion Hybrid Search (2026-10-29)

#### Added
- **Reciprocal Rank Fusion (RRF) Hybrid Search**: Implemented `reciprocal_rank_fusion` and `search_hybrid` in `services/orchestrator/orchestrator/knowledge_lake.py`, combining dense vector embeddings (Qdrant) and sparse token overlap (PostgreSQL) using $RRF(d) = \sum \frac{1}{k + r_i(d)}$ to boost documents retrieved across both modalities.
- **Exact Symbol Retrieval Boost**: Enhanced `_keyword_search` with an exact substring bonus for strict code identifiers, standards (e.g. `MISRA-C:Rule-10.1`), and symbol lookups.
- **Targeted Codegen Context Enrichment**: Updated `get_language_context` and `services/orchestrator/orchestrator/mission_flow_v2/phases_build.py` to accept query hints from mission contracts and inject targeted hybrid snippets alongside bootstrap docs into specialist codegen prompts.
- **Comprehensive Hybrid Test Suite**: Added 12 new unit tests in `tests/services/test_knowledge_lake_unit.py` covering multi-rank fusion, hybrid fallback modalities, exact symbol bonuses, and exception safety, achieving 87.2% standalone coverage and 92.4% module coverage.

### 20-Language Functional Verification, 41-Agent Operational Lifecycle, and Zero-Hang Windows Installer (2026-10-29)

#### Added
- Added automated functional verification suite for all 20 supported languages and their specialist agents in `tests/services/test_20_languages_functional.py` and standalone script `scripts/test_20_languages_verification.py`.
- Added operational lifecycle verification suite for all 41 registered agents across all tiers (Executive, Interface, Pod Managers, Pod Audit/QC, Support Ring, and Specialists) in `tests/services/test_all_41_agents_functional.py` and standalone script `scripts/test_all_agents_validation.py`.
- Generated execution evidence artifacts: `docs/evidence/language_verification_20_languages.json` (20/20 PASS) and `docs/evidence/agent_validation_all_41_agents.json` (41/41 PASS).
- Added `theFactory-MissionControl-Setup-0.1.0.exe` and `theFactory-Setup.exe` directly in the project root directory for immediate double-click desktop installation.

#### Fixed
- **Zero-Hang NSIS Installer**: Replaced blocking external child process calls (`docker version` and `wsl.exe --status` inside 32-bit SysWOW64) in `apps/mission-control/build/installer.nsh` with instant, pure-native NSIS `FileExists` checks, completely eliminating installer freezes during prerequisite checks.
- **Silent Install & Uninstall Support**: Added `${If} ${Silent} Abort ${EndIf}` in `FactoryPrereqPage` and `un.FactoryDataPage` so headless/silent installs (`/S`) run without hanging on modal GUI dialogs.
- **Desktop Shortcut Reliability**: Added `customInstall` hook in `installer.nsh` ensuring launcher shortcut (`theFactory Mission Control.lnk`) is registered on both the active Windows desktop and user profile desktop, with clean removal upon uninstallation.
- **TypeScript Toolchain Check**: Fixed TypeScript syntax preflight check in `services/pod-worker/pod_worker/toolchains.py` to check `tsc --noEmit` instead of running Node's JavaScript-only `--check` flag on TypeScript files with explicit type annotations.

### Live Synthesis Timeout Governance & Real-Time Telemetry Dashboard (2026-10-28)

#### Added
- Integrated `getOperationsSummary()` into `apps/mission-control/app/(shell)/dashboard/page.tsx` to display true database-wide mission counts across all statuses (109+ missions: Complete, Verified, Clarifying) instead of a hard-capped 30-item sample.
- Added automated 5-second polling interval and an on-demand manual "Refresh" button in Mission Control System Health Snapshot header.
- Added `internal-net` network bridge in `deploy/docker-compose.yaml` ensuring clean internal communication between `sandbox-runner` and `docker-proxy`.

#### Changed
- Extended LLM provider HTTP client timeouts from 20s/60s to 180s across `.env.example`, `deploy/docker-compose.yaml`, and `services/orchestrator/orchestrator/llm_delegation/config.py` preventing premature timeouts during large-scale modular code synthesis with high thinking effort.
- Extended PM Agent feature-contract timeout to 120s across `apps/mission-control/app/api/pm/feature-contract/route.ts` and `services/api-gateway/api_gateway/routers/missions.py` ensuring deep SOW intake completes smoothly without UI abort triggers.
- Re-packaged and re-installed Windows native desktop application (`theFactory-MissionControl-Setup-0.1.0.exe`).

#### Fixed
- Fixed UTF-8 console output encoding in `scripts/run_demo_mission.py` preventing Windows `charmap` UnicodeEncodeErrors.
- Fixed `run_demo_mission.py` to poll server-assigned `mission_id` rather than client provisional ID.

### Enterprise Hardening and Architecture Modernization (2026-10-27)

#### Security & Sandbox Isolation
- Hardened `services/orchestrator/orchestrator/sandbox_exec.py` with non-root UID enforcement (`--user=65534:65534`), process limit (`--pids-limit=256`), and strict file/process ulimits (`--ulimit nofile=1024:2048`, `--ulimit nproc=512:512`).
- Integrated `tecnativa/docker-socket-proxy:edge` in `deploy/docker-compose.yaml` to mediate sandbox runner access without mounting `/var/run/docker.sock` directly or granting root group membership.
- Gated `sandbox-runner` against missing or placeholder `INTERNAL_SERVICE_API_KEY` configurations.
- Upgraded Trivy container scanning in `.github/workflows/ci.yml` to blocking `exit-code: 1` with managed `.trivyignore`.

#### Architecture, Taxonomy & Monolith Decomposition
- Centralized language and paradigm pod domain models into `shared_runtime/thefactory_common/taxonomy.py` with strict static typing.
- Decomposed monolithic `api-gateway/main.py` into modular, typed routers (`system.py`, `operations.py`, `missions.py`).
- Extracted `pod_worker/routes.py` from `pod_worker/main.py`.
- Decomposed Mission Control `chat/page.tsx` into modular domain subcomponents (`ChatConversationList`, `ChatInputArea`, `ChatClarificationPanel`, `ChatSowSection`, `ChatSidebar`) and dedicated helper modules.

#### Local LLM & Egress Protection
- Added first-class local LLM provider support (`OllamaProvider` and vLLM `/v1/chat/completions`) in `services/orchestrator/orchestrator/llm_delegation/providers.py`.
- Replaced silent fallback to external providers with explicit fail-closed `ValueError` rejection on unrecognized LLM providers.
- Added pytest root-pollution session guard in `conftest.py` preventing test artifacts from leaking to repository root.

### Full-repository audit and remediation pass (2026-10-26)

#### Fixed
- `deploy/docker-compose.prod.yaml` and `deploy/docker-compose.staging.yaml` set `MISSION_FLOW_V2_ENABLED: "true"` and `LANGGRAPH_ENABLED: "false"` (plus `LANGGRAPH_CHECKPOINTER_SETUP: "false"` in prod) so production and staging overlays match the canonical `MissionFlowV2Engine` decision (`UPG-71`).
- `deploy/docker-compose.yaml` dedicated manager workers now match the shared pod workers' language lists (`go` added to `pod-b-dedicated-mgr-worker`; `haskell,ocaml` added to `pod-d-dedicated-mgr-worker`), and `deploy/docker-compose.full-dedicated-agents.yaml` now sets `PYTHON_AST_EXTRACTOR_ENABLED: ${PYTHON_AST_EXTRACTOR_ENABLED:-true}` in `x-dedicated-pod-worker-env`.
- `apps/mission-control/scripts/build-electron.mjs` supports `--electron-only` and `apps/mission-control/package.json` wires `electron:dev` through it so sandboxed preload scripts stay `esbuild`-bundled during local Electron development.
- `.github/workflows/release.yml` orders `release` after `publish-images` (`needs: [staging-validation, publish-images]`) so the Windows installer and GitHub Release never publish before all 16 GHCR images exist.
- Restored `scripts/validate_documentation.py` to 0 errors (added required header metadata to 7 docs and public docstrings to 4 functions in `services/orchestrator/orchestrator/storage_projects.py`) and wired `validate_documentation.py`, `ruff check ... shared_runtime`, and 80% per-module coverage floors for `contract_oracle.py`, `equivalence_execution.py`, and `storage_projects.py` into `.github/workflows/ci.yml` and `Makefile`.
- Added `mathematica` to `SUPPORTED_LANGUAGES` in `.env.example`, removed duplicate header comments, regenerated `docs/evidence/agent_model_inventory_latest.json` on `gemini-3.8-flash`, and updated image counts (`15` pulled by desktop app, `16` published by `release.yml`) across `README.md`, `docs/ELECTRON_INSTALLER.md`, and `apps/mission-control/electron/main.ts`.

### A working game, blocked — and the model nobody was running (2026-08-20)

Review of mission-128c77fd ("Mega Bonk Clone"), which produced a genuinely
playable single-file HTML5 Canvas game and was blocked at
`MISSION_SECURITY_COMPLIANCE_BLOCKED` anyway. Findings verified against the
mission's stored metadata and by running the delivered artifact in a browser.

#### Fixed
- Equivalence failed `language_alignment` for a browser game requested as
  `javascript` and delivered as `html`, even though the CEO's own contract
  listed `["javascript", "html", "css"]`. `_target_language` returned the
  intake scalar whenever codegen reported a language, so the contract's list
  was only reachable in the dead branch where the language is unknown.
  Enforcement now uses the accepted set, published as `accepted_languages`.
- Compliance re-armed equivalence's disabled enforcement switch.
  `_check_equivalence_presence` read `.passed` rather than `.blocking`, turning
  an advisory finding into a required failure one stage later. A missing report
  still hard-fails; one that declared itself non-blocking no longer does.
- Single-file bundles were delivered with their `## FILE` envelope attached.
  The `len(tree_files) > 1` guard in `_write_artifact_to_disk` sent them down
  the raw-write path, so `index.html` began with a stray line before
  `<!DOCTYPE html>` — confirmed in a browser as quirks mode with `<head>`
  content hoisted into `<body>`.
- `GENERATED_OUTPUT_CREATED` permanently advertised a 0-char fallback for a
  mission that delivered 14 KB of real code. The `_chain_event_exists` guard is
  right for phase markers and wrong for outcome records; these now restate in
  place via `_restate_chain_event`.
- Equivalence reported "No explicit deliverable format was specified" while the
  contract named `index.html`, `game.js`, `style.css` and `README.md`.
  `_is_filename_literal` correctly ignores dotted tokens in prose, but
  `deliverables` is structured data and was being skipped by the same guard.
  Declared deliverables are now read separately and the delivered file count is
  reported — advisory only, since one self-contained file can legitimately beat
  four.
- The pod audit verdict — the run's only quality gate — reached neither audit
  store. Every neighbouring stage records an audit event; this one only
  appended a chain event, so `/audit-events` listed 13 events for the mission
  with `MISSION_POD_AUDIT_COMPLETE` absent.
- A stale `ACTIVE-LLM-ROUTE` vault slot routed every agent on every mission to
  `gemini-3.5-flash` while Settings displayed "Gemini 3.7 Flash".
  `MODEL_OPTIONS` had stopped offering 3.5, but `normalizeModel` preserved the
  stored pin, `ALLOWED_LLM_MODELS` still validated it, and `modelOptionFor`
  falls back to the default for any unlisted model. Superseded revisions are
  now migrated forward on read and removed from both allowlists.
- The OpenAI route silently substituted `gpt-4o` whenever the resolved model
  was the profile default, so it ran a much older model than Settings offered
  and `.env` named. The configured model is now honoured.
- `pytest tests/` could not collect 73 modules while each passed when run
  alone. Under the default `prepend` import mode, test directories named after
  real packages (`tests/services/orchestrator`, `tests/services/pod_worker`,
  `tests/shared_runtime`) are importable *as* those packages, so `orchestrator`
  resolved to an empty namespace package for every module collected after them.
  Switched to `importmode = "importlib"` and registered the service roots in
  `conftest.py`. Suite now collects clean.

#### Added
- AGENT-01-PM can look up a product it does not recognise instead of inferring
  from the name. Asked for a "Mega Bonk Clone", the PM had no retrieval path,
  guessed from the name, offered "like Bonk's Adventure" as a clarification
  option, and four agents executed that premise faithfully. Grounding is
  enabled for the feature-contract call only — that is where an unidentified
  name becomes an authoritative premise — via Gemini's server-side search tool,
  so there is no crawler and no new egress host. Grounded text is screened with
  the same detector the gateway uses at intake, a hit downgrades the contract to
  `needs_clarification`, and sources are recorded so a looked-up fact is
  distinguishable from an invented one.

#### Changed
- OpenAI model routes updated to `gpt-5.6` across profiles, allowlists, vault,
  Settings, compose and docs. Superseded `gpt-5.5` pins migrate forward like the
  Gemini ones. The cost ledger carries a **placeholder** `gpt-5.6` rate mirroring
  `gpt-5.5`; replace it with the published rate before running OpenAI spend.
  Historical pricing entries are retained so past missions still price.

### CI restored, and the gates that were not running (2026-08-19)

Pass-3 re-review of `docs/reviews/theFactory_Deep_Code_Review_2026-08-18.md`,
re-deriving every pass-2 disposition from source, a live stack, and mutation
rather than from the disposition table. All of N1–N4 and C4 confirmed fixed.
Then the same treatment applied to GitHub, which no previous pass had looked at.

#### Fixed
- `phases_runtime` read `rqca_enforcement_enabled` three ways; two sites used
  `bool(getattr(...))`, which returns `True` for the string `"false"`. Both were
  on blocking paths — the gate deciding whether a `FAIL` stops `COMPLETE`, and
  the cached-verdict path. All three now use `_setting_bool`.
- `validate_documentation` exited 1 on `main`: three `normalize_*` functions in
  `shared_runtime/mission_types.py` had no docstrings, and the review file itself
  had no metadata header.
- Mission Control E2E asserted the pre-SOW repo flow. `/repo` hands off to the PM
  (`Draft SOW with PM` → `/chat?fromRepo=1`); the test waited 30s for a
  `Launch Mission` button that no longer exists. A second test used a four-way
  `getByText` alternation that matched four nodes and failed strict mode.
  **CI had been red on `main` for five consecutive pushes on these two.**
- Weekly Qualification, red every scheduled run since at least 2026-08-03, had
  three stacked defects — each invisible until the one before it was cleared:
  1. No TLS certs. `deploy/postgres/entrypoint.sh` copies
     `/run/postgres-certs/server.{crt,key}` under `set -e`; the certs live in
     gitignored `deploy/.local`, so on a fresh runner the bind mount was an empty
     directory and postgres exited ~0.5s after start. Compose reported that as
     "unhealthy", which reads like a slow boot.
  2. The stack omitted neo4j, minio and milvus while the env had
     `NEO4J_ENABLED`, `OBJECT_STORAGE_ENABLED` and `MILVUS_ENABLED` true. The
     orchestrator's `/readyz` ANDs in each enabled backend, so readiness was
     unsatisfiable by construction and the gateway returned 502.
  3. `dedicated_agent_canary_rollout.py` sent only an `Idempotency-Key` and **no
     credential at all**, so every mission creation was a 401 — the exact bug
     `tests/services/live_stack_auth.py` was written to prevent. It now resolves
     the key the same way the other live scripts do.

#### Added
- `scripts/write_ci_env.sh` — the CI `.env` recipe, previously inlined in
  `ci.yml`, now shared with `qualification.yml` so the two cannot drift. Every
  override keeps the comment naming the failure that earned it.
- `scripts/wait_for_stack_ready.sh` — polls the gateway **and** the orchestrator
  `/readyz`, and dumps compose state, both readiness bodies and recent service
  logs on timeout. Used twice in qualification: after the initial start, and
  after the auth matrix restores the gateway's `AUTH_MODE` with `up -d`, which
  returns before the container answers.
- `test_rqca_assessment_real_tests_still_pass` — the over-trigger control for the
  fallback→ADVISORY rule. The two existing tests would both pass if the rule
  ignored `source` and downgraded everything; this one fails when the rule is
  mutated to always fire.

#### Notes
- The coverage floors added 2026-08-17 sit after the E2E step in the same job, so
  for five pushes they **never executed on `main`**. A gate an earlier failing
  step prevents from running is indistinguishable from a gate that passes. Both
  run and pass now.
- Item 11 (sandbox out of the orchestrator) closed with live evidence from
  **full-dedicated**, not only condensed: the orchestrator has no `docker.sock`,
  `sandbox-runner` holds it, and execution through it returns exit 0 with real
  stdout for a valid file and exit 1 with a real `SyntaxError` for a broken one.
- Still open and now a decision rather than a defect: `ADVISORY` does not block.
  An LLM outage yields a `COMPLETE` mission labelled `deployment_safe: False`
  instead of a false green. Whether that should block under
  `RQCA_ENFORCEMENT_ENABLED=true` is unresolved.

### Dependabot highs (2026-08-18)

#### Fixed
- Mission Control `js-yaml` override `4.3.0` → `4.3.1` (GHSA-5p4m-2wfm-xmqj).
- Dropped unmaintained `extract-zip` 2.0.1 (CVE-2026-56876 / GHSA-jmr9-qjv8-65gv)
  by overriding `@puppeteer/browsers` to `3.2.1`, which uses OS unzip /
  `modern-tar` instead. No official extract-zip patch exists. Production ZIP
  import still uses `yauzl`. `@electron-internal/extract-zip` (different
  package, electron-builder only) is unchanged.

### Docs — deep-review disposition (2026-08-18)

- Filed `docs/reviews/theFactory_Deep_Code_Review_2026-08-18.md` with
  N1–N4 disposition. Electron is deferred until production, not a defect.

### Honesty pass — fallback QC and review drift (2026-08-18)

#### Fixed
- Tester fallback tests (`source=fallback`, `assert True`) no longer
  produce `qc_verdict=PASS`. Assessment is ADVISORY / `deployment_safe=False`.
- `PORT_TWO_PHASE_ENABLED` Python default is `true`, matching compose.
- Extractor modules for Go / Haskell / Julia / OCaml no longer claim AST
  in their docstrings.

#### Changed
- Knowledge Lake documented as a 42-entry bootstrap seed for four
  languages. ADR row 17: LogicNode graph is Implemented.
- `check_env` warns when `.env` sets `RQCA_ENFORCEMENT_ENABLED=false`.

### Remaining live proofs (2026-08-17)

#### Added
- `scripts/prove_remaining_live.py` plus contract tests.
- Evidence `docs/evidence/remaining_live_proof_20260817.json`: failure
  injection, provider fallback, EDCP consumed Delta, spend-cap pause,
  Chat ZIP import.

#### Fixed
- Delta consumer reads the producer payload (not nested `content`) and
  Redis bytes keys. `LLM_PROVIDER=auto` is unpinned so fallback can run.
- Token usage API includes `routing_sources`.

### Critical-file coverage floors at 80% (2026-08-17)

#### Changed
- `rqca_agent.py` floor raised from 70% to 80%. `sow_estimator.py` and
  `file_tree.py` now have 80% floors. Every gated critical file is at
  least 80%.
- Added RQCA unit tests for docker-unavailable, GUI/library/unmet-dep
  paths, and `_execute_in_sandbox` pass/timeout/compose-missing.

### Live PORT / fail-QC proof and 80% line floor (2026-08-17)

#### Added
- Proof helpers in `scripts/prove_end_state_live.py`: `sow_contract`,
  `port_proof_passed`, `fail_qc_proof_passed`. Tests in
  `tests/scripts/test_prove_end_state_live.py` lock PORT must COMPLETE with
  output files, FAIL QC must not COMPLETE, Python QC uses stdlib
  `unittest`, and a SOW is acceptable without `unpriced_ack`.
- Coverage-gate tests: line 79% fails even when mixed is above 80%;
  Makefile and CI must keep `--line-threshold 80`.

#### Changed
- Docs record live PORT `mission-dc0c8c4e` COMPLETE (`go.mod` + `main.go`)
  and fail-QC `mission-8db1af71` VERIFIED / `MISSION_RUNTIME_QC_BLOCKED`.
  Next work is failure injection, provider fallback, and EDCP live-bus.

### Mission Control UX Lock-In (2026-07-02)

#### Added
- Added actionable PM clarification UI for ambiguous app/game missions with
  recommended defaults, editable answers, and a proceed-with-defaults path.
- Added Mission Detail live-progress indicators that separate working, waiting,
  blocked, retrying, stale, and finished states.
- Added local output-folder status, Open Folder, Copy Path, and VS Code actions
  for generated output and build artifact panels.
- Added follow-up mission context loading so Continue with PM carries prior
  mission summary, output-folder status, build artifacts, and delivery summary.

#### Fixed
- PM feature-contract normalization now asks clarifying questions for
  underspecified interactive apps/games rather than silently making launchable
  assumptions.
- Build-artifact completion gating now blocks expected generated-output missions
  from completing without a durable generated output artifact.
- Mission phase mapping no longer treats unknown delivery/audit event names as
  the intake phase.

#### Validation
- Mission Control focused Vitest passed 36/36 tests.
- Mission Control `npm run build` and `npm run lint` passed.
- Focused orchestrator PM/build-artifact pytest passed 19/19 tests.
- Docker rebuild passed for `deploy-mission-control:latest` and
  `deploy-orchestrator:latest`.

### Repository ZIP Import Hardening (2026-07-02)

#### Fixed
- Removed committed `.pytest-tmp/` test artifacts and ignored future pytest temp
  output.
- Hardened Mission Control repo ZIP import/review with shared upload validation,
  required review `archive_sha256`, selected-path inclusion outside the display
  slice, authoritative zero-byte metadata, stricter root-prefix matching, and
  typed review errors.
- Migrated `/repo` from stale GitHub JSON intake to local ZIP FormData import and
  review, with archive metadata summaries and updated e2e coverage.

#### Validation
- Mission Control `npm run lint`.
- Mission Control `npm run test` passed 87/87 tests.
- Mission Control `npm run test -- app/api/repo` passed 22/22 tests.
- Targeted Playwright repo-intake e2e passed.

### Security Alert Remediation (2026-06-30)

#### Fixed
- Replaced RQCA HTML artifact smoke regex parsing with `HTMLParser`-based
  extraction and metadata collection for CodeQL alert #338.
- Restricted Mission Control file previews to raster image types and normalized
  attachment filenames before UI display and source-bundle metadata use for
  CodeQL alert #337.
- Refreshed Python service base-image digests across orchestrator, gateway,
  worker, dashboard, protocol-bus, and agent-runtime Dockerfiles so rebuilt
  images consume the fixed Debian OpenSSL package for Trivy alerts #330-#336.

#### Validation
- `python -m ruff check services\orchestrator\orchestrator\rqca_agent.py tests\services\test_runtime_qc_unit.py`
- `python -m pytest -o addopts= tests/services/test_runtime_qc_unit.py --basetemp .pytest-tmp`
- Mission Control `npm run lint`.
- Orchestrator Docker image rebuild passed, and `dpkg-query` inside the rebuilt
  image reported `openssl` version `3.0.20-1~deb12u2`.

### Phase 8 Coverage and INF-008 Audit Closure (2026-06-30)

#### Added
- Mission Flow v2 strict-mode tests for attachment parsing/degradation, PM
  clarification emit failures, FETCH knowledge-ready broadcast, CEO delegation
  with PORT setup, pod-standard thin coverage and audit, artifact disk writing,
  runtime QC, DEPABS execution, fusion ordering, and completion gates.
- Failure-injection regression coverage for storage fallback/readback behavior,
  protocol-bus Redis failure/backpressure paths, worker auth/emit/runtime failure
  handling, and provider fallback/degraded-result paths.

#### Fixed
- Mission Flow v2 fusion now imports the real `orchestrator.neo4j_store` adapter
  for Neo4j depth sorting.
- `INF-008` is closed: compose internal service-key defaults fail closed, and the
  production audit now verifies operations/observability evidence correlation for
  full-dedicated strict mission evidence and DORA metrics.

#### Validation
- `tests/services/test_mission_flow_v2.py` passed with 81 tests and
  91.56% line / 71.69% branch coverage for `mission_flow_v2/`.
- The broader related Phase 8 suite passed with 170 tests and 92.43% line /
  74.70% branch coverage.
- `python scripts/production_review_audit.py --json` passed 23/23 checks.

### Verification & Reporting Hardening — Phase 1 (2026-06-29)

#### Added
- `UPDATE_PLAN_VERIFICATION_HARDENING_2026-06-29.md` — phased plan to make
  artifact verification enforce correctness, not just digest integrity. Surfaced
  by a live "Modern Neon Pong" chat-intake mission that reached `COMPLETE` while
  delivering a `.js` file against a "single self-contained HTML file" contract,
  corrupting non-ASCII characters, and mislabeling the run as `LEGACY V1`.
- Artifact-format gate in `equivalence_verifier.py`
  (`_check_artifact_format`): when the feature contract names a deliverable
  format, the packaged artifact extension must match. Required check — a
  mismatched format now fails verification and blocks under RQCA enforcement.

#### Changed
- `equivalence_verifier.py` acceptance-criteria check now evaluates per-criterion
  keyword coverage against the generated code and description and reports which
  criteria are unaddressed, instead of always returning `manual_review`.
- Separated integrity from correctness (Phase 1c): the artifact `verification`
  block is tagged `verification_scope="integrity"` (digest/signature only), the
  equivalence report is tagged `verification_scope="correctness"`, the integrity
  check copy clarifies it attests bytes-intact rather than runnable, and the
  Mission Control `EquivalenceReportPanel` explains that a passing integrity
  check does not mean the artifact runs or meets the contract.
- Tracked the plan in `CURRENT_TODO.md`, `HANDOFF_CURRENT.md`,
  `IMPLEMENTATION_STATUS.md`, and the documentation index.

#### Validation
- `tests/services/test_equivalence_verifier_unit.py` and
  `tests/services/test_build_artifacts_unit.py` pass, including a Neon Pong
  regression (HTML contract + `.js` artifact → required failure + block) and
  integrity-scope assertions.
- Equivalence-touching integration suites, `ruff check services tests scripts`,
  Mission Control `tsc` lint and 74 vitest tests, and
  `scripts/validate_documentation.py` all pass.

### Final Audit Rebuild Lock-In (2026-06-27)

#### Changed
- Rebuilt the full dedicated-agent Docker stack after the Phase 13 smoke fix and
  refreshed the active docs to make that rebuilt runtime the current status
  baseline.
- Updated `docs/evidence/phase13_smoke_latest.json` with the rebuilt-stack
  smoke mission `mission-b95ea912-94f8-4be8-8f7e-3cdce61cb7a7`, which reached
  `COMPLETE`, returned events and chain trace, retrieved one build artifact, and
  passed Python artifact syntax validation.

#### Validation
- `docker compose --env-file .env -f deploy\docker-compose.yaml -f deploy\docker-compose.full-dedicated-agents.yaml --profile full-dedicated-agents up -d --build ...`
- API gateway `/readyz`, orchestrator `/readyz`, and Mission Control shell
  checks passed after rebuild.
- `python scripts\phase13_smoke.py --gateway-base-url http://127.0.0.1:8100 --orchestrator-base-url http://127.0.0.1:8101 --timeout-seconds 240 --poll-seconds 5 --output-file docs\evidence\phase13_smoke_latest.json`

### Active Docs Reconciliation (2026-06-27)

#### Changed
- Rewrote the active current-state docs (`CURRENT_TODO.md`,
  `HANDOFF_CURRENT.md`, and `IMPLEMENTATION_STATUS.md`) so older phase notes
  no longer appear as active priorities.
- Kept Phase 13 backend/API smoke as the current proof point at that time and
  moved the remaining UI, failure-injection, provider-fallback, `make validate`,
  then-open `INF-008`, and Phase 8 coverage items into explicit gaps.
- Archived superseded phase, legacy, and duplicate enterprise documents under `docs/archive/2026-06-27/` and removed them from the active docs index.

### Documentation Current-State Cleanup (2026-06-27)

#### Changed
- Added `docs/README.md` as the GitHub docs landing page with current
  application status, proof points, remaining gaps, and navigation.
- Updated the root README and documentation index to reflect the Phase 13
  backend/API smoke proof, the remaining UI/failure/fallback validation gaps,
  and the then-current `22/23` production-audit baseline.

### Audit Phase 13 End-to-End Smoke (2026-06-27)

#### Fixed
- Added `MISSION_RUNTIME_QC_SKIPPED` and `MISSION_RUNTIME_QC_BLOCKED` to the
  orchestrator `MissionEvent` type so persisted runtime-QC lifecycle events do
  not crash mission event and chain-trace readers.

#### Added
- Added `scripts/phase13_smoke.py` and `make phase13-smoke` for the backend
  Phase 13 smoke path: readiness probes, mission creation, authenticated mission
  polling, event/chain-trace validation, build-artifact retrieval, and Python
  syntax validation with `ast.parse()`.
- Committed the latest Phase 13 smoke evidence at
  `docs/evidence/phase13_smoke_latest.json`.

#### Validation
- `python scripts\phase13_smoke.py --timeout-seconds 240 --poll-seconds 5 --output-file docs\evidence\phase13_smoke_latest.json`
- `python -m pytest -o addopts= tests\scripts\test_phase13_smoke.py tests\services\test_type_annotations.py --basetemp .pytest-tmp`
- `python -m ruff check scripts\phase13_smoke.py tests\scripts\test_phase13_smoke.py services\orchestrator\orchestrator\models.py tests\services\test_type_annotations.py`

### Audit Phase 12 Documentation Drift (2026-06-26)

#### Changed
- `make validate` now runs current-source documentation validation and a
  non-mutating OpenAPI drift check before schema/catalog/test gates.
- `scripts/export_openapi.py` now supports `--check`, which fails when committed
  OpenAPI snapshots differ from the current FastAPI apps and tells maintainers to
  regenerate the specs.
- Refreshed `docs/openapi/orchestrator.v1.json` after the new check identified
  drift from the current orchestrator app.
- Production audit check `DOC-006` now verifies Phase 12 documentation drift
  controls: current top-level docs, Codex standards, OpenAPI snapshots, and
  validation wiring.
- Added public-docstring validation for `shared_runtime/*.py` and
  `services/orchestrator/orchestrator/storage_*.py`, then documented the public
  storage/shared-runtime functions covered by that gate.
- Reconciled architecture diagrams to the live `MISSION_FLOW_V2_ENABLED=true`
  default and the current 41-agent registry, including AGENT-36-GO,
  AGENT-37-HASKELL, AGENT-38-OCAML, and AGENT-39 through AGENT-41 support
  capabilities.
- Added current metadata, validation commands, and active breaking-change
  coverage to `MIGRATION.md`.

#### Validation
- `python scripts/validate_documentation.py`
- `python scripts/export_openapi.py --check`
- `python scripts/production_review_audit.py`
- `python -m pytest -o addopts= tests\scripts\test_production_review_audit.py --basetemp .pytest-tmp`
- `python -m ruff check scripts\export_openapi.py scripts\production_review_audit.py tests\scripts\test_production_review_audit.py`

### Application Scope Cleanup and Fallback Visibility (2026-06-21)

#### Changed
- Removed the tracked `sites/thefactory-site` marketing website package from the
  application worktree so current development stays focused on Mission Control
  and runtime services.
- Mission Control chat now preserves PM feature-contract degraded/fallback
  metadata and displays a warning in the Feature Contract panel when planning
  output is fallback/degraded instead of confirmed live LLM output.

#### Notes
- The removed site was not part of the application runtime.
- A fresh app run is still required to verify PM launch behavior from `/chat`.

#### Validation
- `npm --prefix apps\mission-control run lint`
- `npm --prefix apps\mission-control run build`
- `python -m pytest tests\services\test_mission_flow_v2.py tests\services\test_runtime_unit.py -q`
- `git diff --check`

### MissionFlow V2 Clarification and Artifact Visibility Rebuild (2026-06-18)

#### Fixed
- Normal ready-path MissionFlow V2 no longer emits `MISSION_CLARIFYING`; ready missions now proceed directly from `PM_INTAKE` to `MISSION_FETCH`.
- Runtime QC skipped paths now persist `runtime_qc_report` plus `MISSION_RUNTIME_QC_SKIPPED`, making disabled TESTDATA/RQCA behavior visible in mission detail and event history.
- Mission Detail generated-output panel now fetches build artifact detail records, displays filename/storage/status/size/digest, and clarifies that generated code is database-backed unless explicitly exported.
- Runtime QC panel now displays skipped QC with the configured reason.

#### Validation
- `python -m pytest tests\services\test_mission_flow_v2.py tests\services\test_runtime_unit.py -q`
- `python -m ruff check ...`
- `npm --prefix apps\mission-control run lint`
- `npm --prefix apps\mission-control run build`
- `git diff --check`
- Full-dedicated Docker images rebuilt for orchestrator, API gateway, Mission Control, pod workers, and dedicated agents.

### Public README Development Status Correction (2026-06-18)

#### Changed
- Updated the public README to state that theFactory is still in active
  development and is not production-ready.
- Replaced production-readiness language with the current application status:
  PM/LLM routing is partially proven, but the PM chat to completed mission path
  still needs a fresh end-to-end run to `COMPLETE` with non-empty generated
  artifacts.
- Added the current highest-priority issues directly to the README so public
  readers see the active blockers before interpreting architecture sections as
  release claims.

### PM Launch Gate and Mission Control Report Fixes (2026-06-18)

#### Fixed
- **PM clarification responses could still be launched** — Mission Control now
  withholds the launchable Feature Contract when the PM route returns clarifying
  questions, preventing an operator from confirming a mission that PM already
  marked as not ready.
- **Confirmed launches still looked like drafts to mission intake** — explicit
  Feature Contract launch now compacts the PM conversation context and persists
  `user_intent: finalize_plan`, `launch_confirmed_at`, and
  `launch_source: feature-contract-confirmation` in mission metadata.
- **FastAPI validation failures surfaced as opaque 422s** — the Mission Control
  API client now converts FastAPI validation arrays into actionable messages and
  tests cover mission creation idempotency plus readable 422 errors.
- **Mission Control report findings** — the global 404 now renders inside the
  Mission Control shell; stale `/history`, `/logic-nodes`, and `/repo-import`
  paths redirect to the canonical shell routes; the header action now says `View
  Missions`; PM chat history rows now include persisted preview/timestamp
  metadata.

#### Validation
- `npm --prefix apps\mission-control run lint`
- `npm --prefix apps\mission-control test -- app/api/gateway/[...path]/route.test.ts app/lib/api-client.test.ts`
- `npm --prefix apps\mission-control run build`
- `git diff --check`
- Docker image rebuilt: `deploy-mission-control:latest`

### PM Chat Launch Confirmation Attempt (2026-06-18)

#### Changed
- `edb7846` attempts to treat proceed-style replies, including `procced` and
  `procede`, as mission launch confirmation when a Feature Contract already
  exists, instead of sending another PM/preview request.

#### Notes
- The change passed `npm --prefix apps\mission-control run lint`,
  `npm --prefix apps\mission-control run build`, and `git diff --check`, but the
  operator reported the live retest still did not work. Treat this as an
  attempted fix that needs request/response capture on the next run.
- After the failed retest, the app was stopped and rebuilt: local Mission Control
  production output plus Docker images for `orchestrator`, `api-gateway`, and
  `mission-control` were rebuilt. The stack was left stopped.

### PM Chat Context and Mission Launch Handoff (2026-06-18)

#### Fixed
- **PM chat had useful context, but mission launch lost it** — Mission Control
  now sends compact PM conversation context, decision memory, working contract,
  attachment labels, and finalize intent into PM feature-contract generation
  (`525b930`).
- **Long mission briefs were truncated before mission intake** — mission launch
  now builds the launch prompt from full user-authored messages with a larger cap
  and stores `conversation_context` plus `user_intent` in mission metadata.
  Mission-flow v2 intake forwards those fields to PM contract generation
  (`37f0779`).
- **Operations status false negative** — Mission Control operations callers now
  use gateway-accepted minimum limits instead of `0`, removing the `422` that
  mislabeled a healthy runtime as offline (`525b930`).

#### Notes
- The live Iron Meridian mission
  `mission-c228332b-4f4e-4941-8e52-eb7494627045` paused in `CLARIFYING` because
  the pre-fix prompt was truncated at `Defeat c`. Use a fresh mission after
  restart to verify the new launch path.

### PM/LLM Delegation Workflow Fixes (2026-06-17)

#### Fixed
- **PM agent / missions produced canned 1 KB stubs** — root-caused to a chain of
  LLM-delegation defects, not the data plane:
  - `LLM_PROVIDER=gemini` was overridden for OpenAI-pinned agent profiles whenever
    an OpenAI key was present, forcing `gpt-5.5` → 400 → circuit breaker → fallback
    (`4fdab0a`).
  - `providers.py` ignored Mission Control vault keys (read a non-existent package
    export); now reads `current_vault_secrets` from `.config` (`44f557f`).
  - Gemini payload used `generationConfig.thinking_level`; corrected to
    `generationConfig.thinkingConfig.thinkingLevel` (camelCase), the cause of the
    final Gemini 400 (`b6d0848`).
  - Delegation hardening (`664a5cd`): no cross-provider cascade when `LLM_PROVIDER`
    is pinned (prevents the gpt-5.5 breaker storm); deterministic PM fallback now
    flagged `degraded=True`; Gemini key sent via `x-goog-api-key` header (kept out
    of URL logs) with 4xx bodies logged for diagnosis.
- `.env` `LLM_PROVIDER` switched `openai` → `gemini`.

#### Notes
- PM feature-contract API happy path is now observed green (`source: llm`,
  `model_provider: gemini`, `model: gemini-3.5-flash`). A fresh full mission to
  COMPLETE is still required before EDCP-02+. UI surfacing of degraded mode, a
  provider preflight test, and app-driven provider/model selection remain (see
  CURRENT_TODO).

### Mission Control Vault Auth Self-Heal + Full CI Remediation (2026-06-16)

#### Fixed
- **Standalone Mission Control databases page "not authorized"** — the standalone
  UI (port 3000) sent a stale `OPERATOR-API-KEY` from the host vault, which the
  gateway rejected (401). Removed the stale vault slot and added a self-heal in the
  Next.js gateway proxy (`api/gateway/[...path]/route.ts`): on a 401/403 from a
  vault operator key it now retries with `INTERNAL_SERVICE_API_KEY`.
- **CI green again** after a multi-layer cascade of pre-existing failures:
  - Dependabot: `vite 8.0.10 → 8.0.16`, `tmp 0.2.6 → 0.2.7`.
  - E2E: 4 Playwright specs updated for the Phase 2B tabbed mission-detail layout
    (click the owning tab before asserting `hidden`-tab panels).
  - Python: `runtime.py` imports `current_vault_secrets` from
    `llm_delegation.config` (consistent with `agent_integrations.py` /
    `routes/internal.py`), fixing 7 ImportErrors.
  - Lint: ruff I001 import-block ordering in `runtime.py`.
  - Coverage: new `_llm_recommendation_for_agent` branch test restores
    `agent_integrations.py` to its 100% module threshold.
  - Release Trust: build-provenance attestation skipped on private repos (the
    feature is unavailable there) and run normally on public/org repos.

#### Known
- Historical note: `js-yaml` was later pinned to `4.3.1` (see Unreleased
  Dependabot highs). The old `≤4.1.1` medium is no longer the open finding.

### Extended Data Stores Enabled by Default (2026-06-13)

#### Changed
- **Milvus, Neo4j, and MinIO/object storage now on by default** — all three
  containers already started automatically in the base compose stack; the
  application-level integration flags now match:
  - `settings.py`: `milvus_enabled`, `neo4j_enabled`, `object_storage_enabled`
    dataclass defaults and `from_env()` fallbacks changed `False → True`.
  - `docker-compose.yaml`: `MILVUS_ENABLED` default changed `false → true`.
  - `docker-compose.dev.yaml`: removed hard `NEO4J_ENABLED: "false"` and
    `OBJECT_STORAGE_ENABLED: "false"` overrides so the dev stack now runs all
    three stores by default (same as staging/prod).
- **Documentation updated** — `README.md` data systems table, `SETTINGS_REFERENCE.md`,
  `DEVELOPER_ONBOARDING_GUIDE.md`, `ARCHITECTURE.md`, `COMPOSE_ENVIRONMENT_PROFILES.md`,
  and `IMPLEMENTATION_STATUS.md` all updated to reflect new defaults.

### Multiagent Audit — Remaining HIGH Items (2026-06-13)

#### Fixed / Resolved
- **LangGraph thread ID design clarified** (`langgraph_lifecycle.py`) — Added code comment
  explaining the stable `prefix:mission_id` format is intentional for stateful resumption
  (same mission_id must re-use the same thread to continue from the last checkpoint).
  Added DEBUG log of the thread_id for traceability. Safety relies on UUID-v4 mission IDs
  never being reused — enforced by the `missions` table PRIMARY KEY constraint.
- **Heartbeat interval mismatch guard** (`heartbeat_service.py`) — Added module-level
  warning when `AGENT_HEARTBEAT_STALE_SECONDS < 3 × AGENT_HEARTBEAT_INTERVAL_SECONDS`.
  Catches operator misconfiguration before it causes agents to appear spuriously stale
  (pod/specialist agents default to 15 s intervals vs the orchestrator's 5 s default).
- **Agent health coverage in `/health` endpoint** (`main.py`) — The `/health` response now
  includes `agents_total`, `agents_with_heartbeat`, `agents_missing_heartbeat`, and
  `agents_missing_ids`. Also logs a WARNING at health-check time for any registered agent
  with no recent heartbeat, making it visible when `agent-runtime` or `pod-worker` is down.
- **Sigma lane handler verified** (`main.py:505`) — Confirmed `handlers = {"sigma":
  _handle_sigma_knowledge_ready}` is correctly wired at startup. Handler re-checks
  PostgreSQL `is_stocked` on receipt and logs a WARNING on write/broadcast divergence.
  Removed from open issues — no code change needed.

### Multiagent System Bug Fixes (2026-06-13)

#### Fixed
- **Silent exception swallowing** — four locations where `except Exception: pass` or bare
  `except Exception:` gave operators zero visibility into failures:
  - `is_agent.py` — `_knowledge_is_indexed` and `_knowledge_is_current` now log at DEBUG
    when a storage error forces a `False` fallback (was silent, causing repeated re-indexing).
  - `dependency_absorption.py` — DEPABS LLM replacement failure now logs at WARNING with
    language/library context and returns `{"error": str(exc)}` so callers can detect it.
    Also added missing `logging` module + `LOGGER` to this file.
  - `knowledge_embeddings.py` — outer `except Exception` in `_record_embedding_usage` now
    logs at DEBUG (cost-ledger failures are non-fatal but should be observable).
  - `port_coordinator.py` — AIM extraction and specialist plan failures now log at WARNING
    with mission_id instead of silently degrading.
- **Port extraction degradation flag** — `coordinate_port_extraction()` now returns
  `"extraction_degraded": True` when either the AIM extraction or specialist plan fell
  back to an error stub, so RQCA and downstream agents know to expect reduced fidelity.

### Knowledge Lake Unit Tests (2026-06-13)

#### Added
- **`tests/services/test_knowledge_lake_unit.py`** — 37 new tests covering the entire
  `knowledge_lake.py` module (previously zero coverage): `_embedding_key_available`,
  `_semantic_search_enabled`, `is_stocked`, `index_documentation`, `_mirror_to_qdrant`,
  `query_documentation` routing, `_vector_search` (including a regression test confirming
  `content={"combined_text": concept_key}` and `task_type="RETRIEVAL_QUERY"` are passed),
  `_keyword_search`, and `get_language_context`.
- **Embeddings tests** — 5 new tests appended to `test_knowledge_embeddings_unit.py`:
  Gemini happy path, `task_type` forwarding to the Gemini API body, `RETRIEVAL_QUERY`
  correctly propagated, and `KNOWLEDGE_EMBEDDING_API_KEY` overriding both `GEMINI_API_KEY`
  and `OPENAI_API_KEY`.
- **LangGraph PgBouncer guard test** — 1 new test in `test_langgraph_lifecycle_unit.py`
  asserting that an empty `LANGGRAPH_CHECKPOINTER_POSTGRES_URL` returns False (rather than
  silently falling back to the PgBouncer URL and corrupting checkpoint state).

### Knowledge Embedding Key + Semantic Search Gate (2026-06-13)

#### Added
- **Dedicated Embedding API Key**: New `KNOWLEDGE_EMBEDDING_API_KEY` env var (wired through
  `settings.py` and `docker-compose.yaml`) lets operators use a separate API key for embedding
  calls, independent of the global `GEMINI_API_KEY` / `OPENAI_API_KEY` used for LLM generation.
  Both `_gemini_embedding` and `_openai_embedding` prefer this dedicated key when set.
- **Embedding Key Gate in Semantic Search**: `_semantic_search_enabled()` in `knowledge_lake.py`
  now also checks that a real API key is actually available (via the new dedicated key or the
  matching provider env var) before enabling Qdrant indexing. Previously it only checked provider
  name and Qdrant enabled-flag, so deterministic hash vectors were being silently written to Qdrant
  even with no provider key configured.
- **Settings UI — Knowledge Embeddings Panel**: A new "3. Knowledge Embeddings" section in the
  Settings page explains the embedding configuration, the `deterministic` compose default, the
  `KNOWLEDGE_EMBEDDING_API_KEY` env var, and how to enable real semantic search.

#### Changed
- **Qdrant Vector Size Default**: Raised `qdrant_vector_size` default from 64 to 256 in
  `settings.py` and `docker-compose.yaml`. 64 dimensions is too low for meaningful semantic
  separation between code documentation chunks; 256 is the practical floor for cosine similarity.

### PM Chat Intake & Gateway Auth Fixes (2026-06-13)

#### Added
- **Chat Session Auto-Save**: PM Agent Chat now persists the active conversation
  to `localStorage` as messages arrive (capped at `MAX_HISTORY_SESSIONS`), so a
  reload no longer loses in-progress sessions.

#### Changed
- **Resilient Contract Fallback**: When the PM feature-contract call fails and
  the builder-preview fallback also fails, the chat surfaces a combined error
  message instead of masking the original failure with the fallback error.

#### Fixed
- **Dropped Request Fields**: `createBuilderPreview` and `createPmFeatureContract`
  now normalize camelCase request fields (`viewMode`, `requestedTargetLanguage`)
  to the snake_case keys the API gateway expects. Previously the index signature
  on the request types let camelCase keys serialize silently, so the requested
  target language was discarded before reaching the backend.
- **Gateway Operator-Route Auth**: `deploy/docker-compose.yaml` now passes
  `ORCHESTRATOR_ADMIN_API_KEY`, `ORCHESTRATOR_READONLY_API_KEY`, and
  `ORCHESTRATOR_API_KEYS` to the `api-gateway` service so operator-route auth has
  the same key environment as its role map.
- **Lint Gate**: Split the aliased `redis.exceptions` import in
  `services/orchestrator/orchestrator/runtime.py` onto its own line to satisfy
  the `ruff` import-sorting rule (I001) that was failing the Lint and Test gate.

## [1.1.0] - 2026-05-23

### Enterprise Hardening & Native Windows Conversion

#### Added
- **Multi-Modal Context Ingestion**: PM Agent now accepts PDF, Word, Markdown, and PowerPoint documents. IS Agent indexes these into the Qdrant Knowledge Lake for specialist consumption.
- **Certified Specialist Army**: All 41 agents professionally grounded with industry standards (MISRA C, PEP 8/604, OWASP, etc.) and senior-level expert personas.
- **Enterprise Diagnostics**: New system_maintenance.py utility in Orchestrator for generating sanitized diagnostic bundles and full stateful database backups.
- **Native Windows Build Chain**: Configured Electron and NSIS for professional .exe installer generation with location selection, progress bars, and uninstallation support.
- **GitHub Actions Release Pipeline**: .github/workflows/release.yml for automated building, signing, and publishing of Windows releases on version tags.
- **Infrastructure Probes**: Electron app now checks for Docker availability on startup; Orchestrator health now includes Jaeger reachability.

#### Changed
- **Admin Mode Enabled**: Removed redundant Operator Key/Unlock systems. The application is now fully unlocked by default for local-first Windows usage.
- **Refactored API Gateway**: Decomposed massive create_mission route into specialized handlers; unified LLM builder previews behind a single dispatcher.
- **Security Hardening**: Integrated PII redaction middleware into the LLM delegation chain; injected strict enterprise security headers (HSTS, CSP, etc.).
- **Observability Upgrade**: Correlated OTEL trace IDs across API Gateway, Orchestrator, and database stores (Qdrant, Neo4j) for unified agent diagnostics.
- **UI Architecture**: Migrated mission detail pages from dynamic routes (/missions/[id]) to static Electron-compatible routes (/missions/detail?id=...).

#### Fixed
- **LLM Validations (CR-01)**: Updated model profiles to valid 2026 routes (gpt-5.5, gemini-3.5-flash).
- **God Function Factor (CR-02)**: Decomposed dvance_mission_lifecycle_v2 into maintainable state handlers.
- **Docker Build Integrity (H-03/H-06)**: Pinned all base image digests; resolved credsStore pull failures.
- **Database Resilience**: Fixed foreign key violations in Knowledge Lake indexing; added automatic system-mission record creation on startup.
- **Indentation & Syntax**: Resolved several critical Python syntax errors in mission_flow_v2.py and pi_gateway/main.py introduced during refactoring.

---

### Demo Mission Infrastructure (2026-05-22)

#### Added
- `scripts/run_demo_mission.py` (new, 467 lines) — end-to-end demo mission runner:
  - Pre-flight connectivity and LLM provider checks before submission
  - Submits a `BUILD_NEW` mission with a built-in prompt for Python, JavaScript, or TypeScript
  - Polls state to terminal, prints live phase progression, reports chain trace summary
  - Reports: PM Feature Contract, CEO Refined-IR Contract, generated output (with source=llm/fallback), PM Delivery Summary, FETCH result, build artifacts, generated code preview
  - Writes timestamped evidence JSON to `docs/evidence/demo_mission_<ts>.json`
  - Custom prompt via `--prompt`, language via `--language`, connectivity-only via `--dry-run`
- `docs/DEMO_MISSION_SETUP.md` (new) — step-by-step setup guide: TLS cert generation, `.env` creation, secret generation, LLM provider configuration, stack startup, result interpretation

#### Changed
- `Makefile` — added `demo`, `demo-js`, `demo-ts`, `demo-check` targets

---

### Phase 8 — FETCH Phase Completion (2026-05-22)

#### Added
- `services/orchestrator/orchestrator/knowledge_lake.py` (new, 369 lines) — Qdrant-backed semantic query layer for the Knowledge Lake:
  - `is_stocked(language)` — checks whether bootstrap docs for a language are indexed
  - `query_documentation(language, concept, top_k)` — vector similarity search with keyword-overlap fallback
  - `index_documentation(language, library, content)` — upserts a documentation chunk with deterministic embedding
  - `get_language_context(language)` — merged documentation text for prompt injection, capped at 8,000 chars
  - `broadcast_knowledge_ready(languages, mission_id)` — publishes Protocol Sigma `knowledge_ready` event to the protocol bus; fire-and-forget, never blocks mission progression
- `tests/services/test_is_agent_fetch_unit.py` (new, 465 lines) — 30 unit tests covering:
  - `detect_required_languages`: explicit target, TypeScript → js+ts expansion, source-code sniffing, unsupported language fallback
  - `run_fetch_phase`: per-language indexing, skip/error capture, result schema, storage-failure isolation, empty-language handling
  - `is_stocked`, `get_language_context`, `index_documentation`, `broadcast_knowledge_ready`, `query_documentation` — all patched offline, no Qdrant required

#### Changed
- `services/orchestrator/orchestrator/mission_flow_v2.py` — `_prepare_fetch_phase` now imports and calls `broadcast_knowledge_ready` after IS Agent indexing completes; Sigma event fires when `knowledge_ready=True` and indexed languages are non-empty

---

### Production Remediation (2026-04-17)

Executed the full 8-finding remediation plan from `docs/reviews/production-remediation-plan-2026-04-17.md`. One finding (pod-d-worker hardening) was a false positive — the service already inherits `*readonly-service-hardening` via YAML anchor.

#### Security
- **OIDC alg-confusion surface removed:** `OIDC_ALLOWED_ALGORITHMS` default flipped from `RS256,HS256` → `RS256` so a forged HS256 token signed with the JWKS public key can never be accepted (api-gateway/main.py:77).
- **Constant-time API-key compare:** `orchestrator/auth.py` now uses `_match_api_key()` with `hmac.compare_digest`; `protocol-bus-mcp/mcp_server.py:410` flipped from `!=` to `hmac.compare_digest`. Eliminates the timing-side-channel on API-key validation.
- **JWT error no longer leaks token fragments:** `api-gateway/main.py:716` logs the exception *class name* only. PyJWT's message can include decoded header/claims.
- **MCP port no longer exposed on 0.0.0.0:** `deploy/docker-compose.yaml` now uses `${MCP_HOST_BIND:-0.0.0.0}:${MCP_HOST_PORT:-8102}:8090`. Prod `.env` must set `MCP_HOST_BIND=127.0.0.1` (documented in `.env.example`).
- **LangGraph fail-open disabled in prod:** `deploy/docker-compose.prod.yaml` sets `LANGGRAPH_FAIL_OPEN: "false"` so checkpointer outages surface instead of silently masking state loss.

#### Observability
- **Structured JSON logging:** new `shared_runtime/logging_config.py` with stdlib-only `JsonFormatter` and `configure_logging(service_name)`. Gated by `LOG_FORMAT` (plain|json, default plain). Wired into all 7 services: api-gateway, orchestrator, pod-worker, audit-worker, agent-runtime, dashboard, protocol-bus-mcp. Prod overlay now sets `LOG_FORMAT: json` for every service.

#### Build
- **Base images pinned to minor+patch+OS release:** all 7 Python Dockerfiles use `python:3.11-slim-bookworm`; mission-control uses `node:22-alpine3.20`. Digest-pinning deferred (tracked in the plan doc).
- **Healthcheck URLs aligned:** 13 Dockerfile HEALTHCHECK and compose healthcheck entries flipped from `/health` to `/readyz` so liveness no longer races startup (`/readyz` is deterministically gated on upstream readiness).
- **`start_app.bat` prod parity:** default path now runs `npm run build && npm run start`; `--dev` flag falls back to `npm run dev` for local iteration.

#### Verification
- `ruff check shared_runtime services tests` → clean.
- `pytest tests` → 999 passed, 5 skipped.

---

### Settings & Vault — Offline Resilience (2026-04-16)

#### Fixed
- **Settings page: agent API key slots invisible when orchestrator offline (Critical):** `loadVaultAndAgents` previously used `Promise.all` causing both the agent-integrations fetch and the vault fetch to fail atomically when port 8100 is unreachable. Replaced with `Promise.allSettled` so the vault API loads independently. All 35 agent vault slots now appear even when the orchestrator is not running.
- **Settings page: vault table only showed 2 rows offline:** Added `STATIC_AGENT_SLOTS` constant (all 35 agents with provider/model from `config/agent_api_keys.yaml`) used as fallback when `snapshot` is null. Agent rows are now built from the live orchestrator snapshot when available, or the static roster otherwise.
- **Settings page: opaque "Failed to fetch" error:** Error banner now clearly distinguishes orchestrator-offline vs actual vault API failures. An amber warning banner reads: *"Orchestrator offline (port 8100 unreachable) — showing static agent roster. Vault keys can still be saved."*
- **Databases page: "Failed to fetch" with no context (High):** Health Overview panel previously surfaced the raw browser `TypeError` when port 8100 was unreachable. Now detects network errors specifically and shows an actionable amber banner: *"Orchestrator unreachable at port 8100. Start the Docker stack to see live database health."*
- **Vault persistence lost on every server restart (High):** No `.env.local` existed, so `MISSION_CONTROL_ADMIN_KEY` was unset and the vault fell back to ephemeral in-memory mode. Created `apps/mission-control/.env.local` with freshly generated AES-256-GCM keys (`MISSION_CONTROL_ADMIN_KEY`, `APPROVAL_HMAC_SECRET`, `MISSION_CONTROL_SESSION_SECRET`, `VAULT_ADMIN_KEY`). After a server restart the vault persists to `~/.thefactory/vault.json`.

---

### Phase 7 — Extractor Provenance and Tooling (2026-04-14)

#### Added
- `services/pod-worker/pod_worker/js_ast_extractor.py` — JS/TypeScript AST extractor using `ast_grep`/`tree-sitter` fallback; extracts functions, classes, imports with `is_async` and return-type metadata
- `services/pod-worker/pod_worker/java_ast_extractor.py` — Java AST extractor; method/class/import extraction with modifier and annotation capture
- `tests/fixtures/extractors/` — externalized fixture corpus with `python_sample.py`, `js_sample.js`, and `java_sample.java` for cross-extractor golden tests
- `tests/services/test_language_extractor_golden.py` — golden regression tests locking function/class/concept extraction output for Python, JS, and Java fixtures
- `reports/ast_vs_regex_comparison.json` — static comparison report: `PythonExtractor` (regex) vs `extract_python_ast` (AST) on Python fixture; both agree on all 6 functions and 2 classes; documents AST-exclusive (`is_async`, return types) and regex-exclusive (concept catalog, parse-resilience) capabilities
- `TestEventSchemaEquivalence` in `tests/services/test_lifecycle_interface_unit.py` — 5 new AST-inspection tests asserting identical event-emission schema across all three lifecycle engine adapters: direct `emit_state_event` call (LegacyV1), `emit_state_event_fn=` kwarg delegation (V2 + LangGraph), locked-down function signature, and canonical `EventType` membership for all inline event-type literals

#### Changed
- `ExtractedConcept` dataclass — added `extraction_method: Literal["ast", "regex"]` and `source_range: dict[str, int] | None` provenance fields
- `pod_worker/main.py` `_handle_running_mission` — LogicNode payloads now include `extraction_method` and `source_range` from `ExtractedConcept`

---

### Phase 6 — Mission Control UI Enhancements (2026-04-14)

#### Added
- **Active Runtime vs Conceptual Architecture toggle** (`agents/page.tsx`): `viewMode` state with toggle buttons in the Filters panel; Runtime mode filters agents to `heartbeat_source === "live"` (falls back to `runtime_class === "shared_worker"`); Conceptual mode shows the full 38-agent registry
- **Lifecycle engine badge** (`missions/[id]/page.tsx`): `lifecycleEngine` derived value maps `phaseDescriptor.model === "v2"` → MissionFlow V2, `routing_version.includes("langgraph")` → LangGraph, else → Legacy V1; rendered as a color-coded `.connection-chip` in Mission Signals panel
- **Audit Evidence panel** (`missions/[id]/page.tsx`): fetches `/internal/missions/{id}/audit-reports` via new `listMissionAuditReports` API client function; renders status chip, score, summary, and findings list; `.catch(() => [])` ensures page loads even on auth failure
- **Feature flag warning banners** (`agents/page.tsx`): `role="alert"` warning block in Runtime Dependencies panel; warns when `consumer_running`, `protocol_ready`, `redis_ready`, or `db_ready` are falsy; error-level banner when `db_ready` is false; info banner when `langgraph_enabled === false`

#### Changed
- `apps/mission-control/app/lib/types.ts` — added `AgentHeartbeatSource` type; added `heartbeat_age_seconds` and `heartbeat_source` to `OperationsAgentRecord`; extended `OperationsAgentsSnapshot.runtime` with `langgraph_enabled`, `langgraph_fail_open`, `langgraph_checkpointer`; added `OperationsAuditReportRecord` type
- `apps/mission-control/app/lib/api-client.ts` — added `listMissionAuditReports(missionId, limit)` function

---

### Phase 5 — Orchestrator Decomposition (2026-04-14)

#### Added
- `services/orchestrator/orchestrator/lifecycle_interface.py` — `LifecycleEngine` Protocol; `MissionFlowV2Engine`, `LangGraphEngine`, `LegacyV1Engine` adapters; `get_lifecycle_engine(settings)` factory replacing inline `if/elif/else` branch in `runtime.py`
- `services/orchestrator/orchestrator/heartbeat_service.py` — extracted `_build_non_pod_heartbeat_payloads`, `_emit_agent_telemetry_event`, `agent_heartbeat_loop`, `AGENT_HEARTBEAT_STALE_SECONDS`
- `services/orchestrator/orchestrator/review_policy.py` — extracted all review approval validation, HMAC-verification, and TTL-check logic
- `services/orchestrator/orchestrator/lifecycle_recovery.py` — extracted `_recover_inflight_lifecycle_tasks`
- `services/orchestrator/orchestrator/storage/` — 6-module façade package: `missions.py`, `agents.py`, `artifacts.py`, `knowledge.py`, `audit.py`, `scaling.py`; `storage.py` becomes a thin re-export shim for backward compatibility
- `tests/services/test_lifecycle_interface_unit.py` — 14 unit tests for `LifecycleEngine` protocol satisfaction, `get_lifecycle_engine` factory flag logic, `MissionFlowV2Engine` delegation, `LangGraphEngine` fall-through, `LegacyV1Engine` event-type regression guard

#### Changed
- `services/orchestrator/orchestrator/main.py` — reduced from **1250 to 423 lines**; retains lifespan, middleware, router wiring, and health/readyz/metrics only
- `services/orchestrator/orchestrator/models.py` — now the single source of truth for `VALID_TRANSITIONS`; duplicate copy removed from `mission_flow_v2.py`
- `tests/services/test_orchestrator_lifecycle_recovery_unit.py` — updated to import from `orchestrator.lifecycle_recovery` (moved from `main.py`)
- `tests/services/test_orchestrator_main_helpers_unit.py` — updated to import from `orchestrator.heartbeat_service`, `orchestrator.routes.internal`, and `orchestrator.routes.operations` (functions moved from `main.py`)
- `tests/services/test_orchestrator_endpoints_extra.py` — updated to import `_build_mission_chain_trace` from `orchestrator.routes.internal`

---

### Mission Control UI — Enterprise Hardening (2026-04-14)

#### Fixed
- **Scroll layout (Critical):** Shell grid container now sets `height: 100vh; overflow: hidden` and the main column sets `overflow-y: auto; height: 100vh` — eliminating the dead-space-on-scroll bug where the sticky sidebar created a phantom document scroll offset
- **Horizontal overflow (High):** Added `flex-wrap: wrap` to `.shell-header-actions`; `flex-shrink: 0; white-space: nowrap` to `.summary-list li` value spans and `.pill` badges; `overflow-x: hidden` to `.shell-main`; prevents button/badge/status text clipping at viewport edge
- **404 not-found renders in shell (High):** Moved `app/not-found.tsx` → `app/(shell)/not-found.tsx` so Next.js wraps 404 pages inside the sidebar/header shell chrome. Changed `<main>` → `<div>` to avoid duplicate landmark; demoted `<h1>` → `<h2>`
- **KPI cards blank on error (High):** Removed `{!error && ...}` guard around `.kpi-grid`; metric cards now render with `0` values when the API errors rather than disappearing entirely
- **Duplicate nav actions (Medium):** Removed redundant "New Mission / Mission Center" buttons from `dashboard/page.tsx` `PageHeader` — they already exist in the persistent shell header on every page
- **File input unstyled (Medium):** Chat page `<input type="file">` now wrapped in a styled `<label className="file-input-label">` with full dark-theme styling, hover state, and proper `:focus-within` ring; native input visually hidden but accessible
- **Root error.tsx `<main>` duplicate (Low):** Changed `app/error.tsx` wrapper from `<main>` to `<div>` for consistency with `(shell)/error.tsx`
- **Temp file removed:** Deleted `apps/mission-control/temp_extract.py` and added `temp_*.py / *.pyc / __pycache__/` to `.gitignore`

#### Added
- **Color-coded status badges (High):** Runtime Health rows in `dashboard/page.tsx` and Runtime Dependencies in `agents/page.tsx` now use existing `.connection-chip.live/.stale/.retrying` classes with `role="status"` and `aria-label` attributes instead of plain text
- **Compact PageHeader variant (Medium):** `PageHeader` component now accepts a `compact` boolean prop; renders a slim border-bottom bar (1.3rem h1, no panel chrome) on all operational pages (Agents, Chat, Missions, LogicNodes, Protocol Bus, Databases, Repo, Settings, Alerts, Builder, Performance, Projects). Home/Launch Pad keeps the full hero panel
- **Dynamic shell header title (Medium):** New `ShellHeaderMeta` client component uses `usePathname()` + `NAV_ITEMS` lookup to display the active page name in the header (e.g., "Local Runtime — Agents") instead of the hardcoded static subtitle
- **HTTPS warning in Settings (Low-Medium):** API base URL input now shows a `.warning-box` when the configured value is non-HTTPS and non-localhost
- **Actionable empty states (Medium):** "Top Mission States" (dashboard) shows "Launch your first mission →" link; Agents Grid distinguishes "no agents found" (backend link to Settings) vs "no agents match filters" (filter hint); Alerts "Active and Recent Alerts" shows "All systems operating normally" when empty

#### Changed
- **Performance page KPI grid semantic HTML:** Changed from `<div role="list"><article role="listitem">` to `<ul><li>` (correct semantic list markup); `.kpi-grid` CSS updated with `list-style: none; margin: 0; padding: 0`
- **Alerts and other pages:** Added `compact` to all PageHeader uses that were missing it (alerts, builder, performance, projects)

---

### Phase 3 (continued) — Orchestrator Decomposition (2026-03-31)

#### Added
- `services/orchestrator/orchestrator/routes/` — new routes package splitting the 2065-line `main.py` into focused modules:
  - `routes/missions.py` (147 lines) — mission CRUD and state transition routes
  - `routes/internal.py` (605 lines) — all `/internal/*` routes: pod assignment, chain trace, logicnodes, knowledge, audit reports, review approvals, build artifacts, partition results, agent heartbeat
  - `routes/operations.py` (263 lines) — all `/internal/operations/*` routes: summary, agents snapshot, events, alerts, projects
  - `routes/_deps.py` (16 lines) — shared `INTERNAL_AUTH_DEP` / `MUTATION_AUTH_DEP` Depends wrappers

#### Changed
- `services/orchestrator/orchestrator/main.py` — reduced from 2065 to 1250 lines via extraction; retains all helpers, lifespan, background tasks, middleware, health/readyz/metrics, and `app.include_router()` wiring. No functional changes.

### Phase 4 — Production Hardening (2026-03-31)

#### Changed
- `deploy/docker-compose.prod.yaml` — comprehensive production overlay: activates `PII_GUARD_MODE=redact` and `PROMPT_GUARD_MODE=block` for api-gateway and orchestrator; tightens circuit breaker to 3 failures / 60s recovery for all dedicated agent workers; reduces protocol bus backpressure limit to 5 000 and extends dedup TTL to 600s; sets `LOG_LEVEL=WARNING` across all services; adds `AUDIT_LOG_ENABLED=true`
- `.github/workflows/ci.yml` — added CycloneDX JSON SBOM generation alongside existing SPDX JSON (both formats uploaded as CI artifacts); SLSA provenance already generated via `actions/attest-build-provenance@v2`

### Phase 3 — Intelligence Layer Upgrade (2026-03-31)

#### Added
- `services/pod-worker/pod_worker/ast_extractor.py` — AST-based Python extraction using the built-in `ast` module; provides `AstFunctionInfo`, `AstClassInfo`, `AstImportInfo`, and `AstExtractionResult` with accurate function/class/import detection, type annotation extraction, decorator capture, and docstring harvesting; graceful fallback on SyntaxError
- `tests/services/test_ast_extractor.py` — 36 unit tests covering function/class/import extraction, async detection, decorator capture, edge cases, and frozen-dataclass immutability
- `tests/services/test_circuit_breaker.py` — 18 unit tests for the CLOSED→OPEN→HALF-OPEN circuit breaker state machine in agent-runtime
- `tests/services/test_protocol_bus_dedup.py` — 8 integration tests for message deduplication (Redis SET NX EX on `correlation_id`) and backpressure (503 + `Retry-After: 5` when queue > limit), including graceful-degradation coverage

#### Changed
- `services/agent-runtime/agent_runtime/main.py` — added `_CircuitBreaker` class (CLOSED/OPEN/HALF states, configurable `CIRCUIT_FAILURE_THRESHOLD` and `CIRCUIT_RECOVERY_SECONDS`); integrated into `_request()` to fail-fast when orchestrator is unreachable; added `AGENT_CIRCUIT_OPEN` Prometheus counter
- `services/protocol-bus-mcp/protocol_bus/mcp_server.py` — added message deduplication via Redis SET NX EX keyed on `correlation_id` (idempotent 200 response with `"deduplicated": true`); added backpressure check via `xlen` against `BACKPRESSURE_QUEUE_LIMIT` (default 10 000) with `Retry-After: 5` header; added `MESSAGES_DEDUPLICATED` Prometheus counter

### Phase 2 — Security Hardening (2026-03-31)

#### Added
- `shared_runtime/pii_guard.py` — PII detection and redaction module; patterns for SSN, credit card, email, phone (US + intl), JWT tokens, hex/base64 API keys, password KV pairs, IP addresses; overlap-aware deduplication; `detect_pii`, `redact_pii`, `has_pii`, `scan_dict_for_pii`, `safe_context_json_redact`
- `shared_runtime/prompt_guard.py` — prompt injection detection and sanitization; patterns for system-tag delimiter smuggling, INST-tag injection, human-turn injection, role override, jailbreak keywords, agent-ID injection, prompt extraction, and base64 content; `check_prompt` returns `InjectionResult` with risk level; `sanitize_prompt` strips known attack vectors
- `tests/services/test_pii_guard.py` — 22 unit tests for all PII detection, redaction, and dict-scanning paths
- `tests/services/test_prompt_guard.py` — 17 unit tests covering all injection patterns, sanitization, and risk-level escalation
- `apps/mission-control/e2e/mission-control-extended.spec.ts` — 13 Playwright E2E tests covering mission failure path, full v2 lifecycle, vault/settings, agents grid, protocol bus monitor, accessibility, and databases page
- `tests/eval/golden_delegation_cases.json` — expanded from 6 to 30 golden delegation cases including all language specialists, 6 adversarial injection cases, and 3 regression/isolation cases
- `docs/runbooks/dr_validation_runbook.md` — DR drill runbook for PostgreSQL backup/restore, full cold-start, orchestrator failure + LangGraph checkpoint recovery, and Redis stream recovery

#### Changed
- `shared_runtime/protocol.py` — added `ReplayDetectedError`, in-process `_InProcessReplayGuard` with lazy-eviction TTL, and `check_replay()` public function for event replay detection
- `services/api-gateway/api_gateway/main.py` — added structured audit log middleware emitting `{audit, method, path, status, duration_ms, trace_id, client_ip_hash}` as structured JSON on every request
- `apps/mission-control/app/api/review/approve/route.ts` — HMAC-SHA256 signature on approval records; `issued_at` / `expires_at` / `hmac_digest` fields sent to orchestrator; configurable `APPROVAL_HMAC_SECRET` and `APPROVAL_TTL_SECONDS`
- `.env.example` — added `APPROVAL_HMAC_SECRET`, `APPROVAL_TTL_SECONDS`, `PII_GUARD_MODE`, `PROMPT_GUARD_MODE`

### Phase 0 — Secret Hygiene & Supply Chain Baseline (2026-03-31)

#### Added
- `.gitleaks.toml` — custom gitleaks config with theFactory-specific API key patterns and CHANGE_ME allowlist
- `.pre-commit-config.yaml` — pre-commit hooks: gitleaks (staged secret scan), ruff lint+format, YAML/JSON validation, large-file guard, private-key detection, no-commit-to-main
- `scripts/rotate_secrets.sh` — secret rotation helper: generates 32-char hex keys for all rotatable env vars, validates .env.example is clean, checks git history via gitleaks
- `shared_runtime/agent_keys.py` — Shannon entropy validation (`validate_key_strength`) and structured key-access logging; keys below 16 chars or 3.0 bits/char emit warnings

#### Changed
- `.github/workflows/security.yml` — added Python + Node license scanning (blocks GPL/AGPL in transitive deps), hardened gitleaks to full history scan with custom `.gitleaks.toml`, added `.env.example` real-secret verification step

### Added
- Documentation governance and archive package:
  - canonical documentation standard in `docs/DOCUMENTATION_STANDARDS.md`
  - canonical data-flow coverage in `docs/ARCHITECTURE_DATA_FLOWS.md`
  - developer and operator guides in `docs/DEVELOPER_GUIDE.md` and `docs/user/OPERATOR_GUIDE.md`
  - archive index in `docs/archive/README.md`
  - repository-tree generator in `scripts/generate_build_map.py` with generated output in `docs/REPOSITORY_BUILD_MAP_2026-03-29.md`
  - documentation maintenance tooling:
    - `scripts/normalize_document_headers.py`
    - `scripts/validate_documentation.py`
- Strategic and mission-flow governance ADR package:
  - `docs/ADR_STRATEGIC_DEFERRED_SCOPE_DECISIONS_2026-03-08.md`
  - `docs/ADR_V2_MISSION_FLOW_ADOPTION_DESIGN_2026-03-08.md`
- Dedicated-agent canary rollout qualification tooling:
  - `scripts/dedicated_agent_canary_rollout.py`
  - `scripts/dedicated_agent_canary_rollout.ps1`
  - `tests/scripts/test_dedicated_agent_canary_rollout.py`
  - `docs/runbooks/dedicated_agent_canary_runbook.md`
  - `docs/evidence/phase37_strategy_auth_canary_2026-03-08.md`
- Qualification matrix automation tooling:
  - `scripts/operator_route_auth_matrix_qualification.py`
  - `scripts/operator_route_auth_matrix_qualification.ps1`
  - `scripts/dedicated_agent_canary_trend.py`
  - `scripts/dedicated_agent_canary_trend.ps1`
  - `scripts/langgraph_v2_prototype_matrix.py`
  - `scripts/langgraph_v2_prototype_matrix.ps1`
  - script unit coverage:
    - `tests/scripts/test_operator_route_auth_matrix_qualification.py`
    - `tests/scripts/test_dedicated_agent_canary_trend.py`
    - `tests/scripts/test_langgraph_v2_prototype_matrix.py`
  - runbook/evidence:
    - `docs/runbooks/qualification_matrix_runbook.md`
    - `docs/evidence/phase38_qualification_matrix_automation_2026-03-08.md`
    - `docs/evidence/operator_route_oidc_matrix_2026-03-08.json`
    - `docs/evidence/dedicated_agent_canary_trend_2026-03-08.json`
    - `docs/evidence/langgraph_v2_prototype_matrix_2026-03-08.json`
- LangGraph LLM node-depth wiring package:
  - pod-manager and specialist provider-backed delegation/planning calls in
    `services/orchestrator/orchestrator/llm_delegation.py`
  - specialist planning LangGraph node and chain event wiring in
    `services/orchestrator/orchestrator/langgraph_lifecycle.py`
  - unit coverage updates:
    - `tests/services/test_llm_delegation_unit.py`
    - `tests/services/test_langgraph_lifecycle_unit.py`
  - validation evidence:
    - `docs/evidence/phase39_llm_node_wiring_hardening_2026-03-08.md`
- Tracing entrypoint wiring regression test:
  - `tests/services/test_tracing_wiring_unit.py`
- Mission-flow runtime enforcement package:
  - canonical PM intake normalization and routing metadata at gateway intake
  - orchestrator chain trace persistence and endpoints for per-mission PM -> CEO -> pod/specialist visibility
  - LangGraph CEO delegation engine with provider-aware LLM calls plus deterministic fallback routing
  - completion-integrity guardrails preventing `COMPLETE` without required execution artifacts
- Mission artifact qualification tooling:
  - `scripts/mission_artifact_qualification.py`
  - `scripts/mission_artifact_qualification.ps1`
  - `tests/scripts/test_mission_artifact_qualification.py`
  - evidence artifacts for both shared and dedicated profiles:
    - `docs/evidence/mission_artifact_qualification_shared_2026-03-08.json`
    - `docs/evidence/mission_artifact_qualification_dedicated_2026-03-08.json`
- Mission-flow status ADR and phase evidence/docs:
  - `docs/ADR_MISSION_FLOW_V2_STATUS_2026-03-08.md`
  - `docs/evidence/phase35_mission_artifact_runtime_integrity_validation_2026-03-08.md`
- Additional distributed tracing wiring modules:
  - `services/pod-worker/pod_worker/tracing.py`
  - `services/audit-worker/audit_worker/tracing.py`
  - `services/protocol-bus-mcp/protocol_bus/tracing.py`
  - `services/dashboard/dashboard/tracing.py`
- Mission Control token sync helper for container-safe styling:
  - `apps/mission-control/scripts/sync-design-tokens.mjs`
  - generated `apps/mission-control/app/generated-tokens.css`

- Frontend Style Guide compliance pass:
  - Typography: `layout.tsx` updated to use Style Guide-specified `Inter` (display) and `JetBrains_Mono` (code) fonts.
  - Dark mode: `globals.css` rewritten with 31-token CSS variable system — SLATE `#0F172A` background, Refinery Violet `#8B5CF6` accent, SLATE-400 muted text, SLATE-700 borders throughout.
  - Reconnect banner: new `components/reconnect-banner.tsx` — accessible `role="alert"` component with retrying/stale states, pre-wired into shell layout ready for SSE connection state.
  - Responsive breakpoints: `globals.css` now includes 1440px (wide desktop) and 1024px (standard desktop) breakpoints per Frontend Design §12.
  - Safari: `-webkit-backdrop-filter` added alongside `backdrop-filter` on shell header.
  - Evidence: `docs/evidence/frontend_style_guide_compliance_2026-03-03.md`

- Pod A/B/C/D language extraction engine:
  - `concept_catalog.py`: 232 regex patterns across 16 routable languages (DYN/SYS/ENT/MATH concept IDs)
  - `language_extractor.py`: base class + 16 per-language extractors (Python, JS/TS, Ruby, PHP, C, C++, Rust, Zig, Java, C#, Scala, Kotlin, MATLAB, R, Julia, Mathematica)
  - Pod-worker `main.py`: wired extraction into `_handle_running_mission` — creates per-concept LogicNodes with confidence scores and source evidence
  - Prometheus metrics: `pod_worker_concepts_extracted_total`, `pod_worker_extraction_latency_seconds`
  - Tests: 38 new tests (extractor accuracy + catalog validation), 32 existing tests pass with no regressions
  - Evidence: `docs/evidence/pod_language_extraction_2026-03-03.md`

- Versioned orchestrator migration framework:
  - `services/orchestrator/orchestrator/migrations.py`
  - `services/orchestrator/orchestrator/migrations/V001_initial_runtime_schema.sql`
  - checksum-tracked `schema_migrations` table enforcement
- Mission Control frontend unit test baseline:
  - Vitest + jsdom test tooling in `apps/mission-control`
  - initial API client tests in `apps/mission-control/app/lib/api-client.test.ts`
- Release trust and promotion controls:
  - promotion policy in `deploy/promotion-policy.json`
  - policy evaluator in `scripts/promotion_gate.py`
  - CI release-trust job with provenance attestation and verification
  - release trust documentation in `docs/RELEASE_TRUST_PROMOTION_GATE.md`
- Long-duration reliability qualification tooling:
  - `scripts/reliability_qualification.py`
  - `scripts/reliability_qualification.ps1`
  - baseline evidence in `docs/evidence/reliability_qualification_baseline_2026-03-03.json`
  - reliability runbook in `docs/LONG_DURATION_RELIABILITY_QUALIFICATION.md`
- Mission Control e2e regression tooling:
  - Playwright config in `apps/mission-control/playwright.config.ts`
  - critical-path e2e suite in `apps/mission-control/e2e/mission-control.spec.ts`
- Protocol Bus MCP service (`services/protocol-bus-mcp`) with:
  - six-protocol payload validation (alpha/beta/delta/sigma/omega/rho)
  - `/send`, `/health`, `/readyz`, `/metrics`, and `/dlq` endpoints
  - payload size enforcement and sender identity checks
- Infrastructure hardening updates in `deploy/docker-compose.yaml`:
  - restart policies, log rotation, healthchecks, resource controls
  - dedicated `hgr-network`
  - optional extended data plane services (MinIO/Milvus profile)
  - Jaeger and protocol-bus-mcp service definitions
- Redis runtime config at `deploy/redis/redis.conf`.
- Worker metrics endpoints in pod-worker and audit-worker.
- Worker readiness endpoints:
  - `services/pod-worker`: `/readyz`
  - `services/audit-worker`: `/readyz`
- Monitoring scrape and alert expansions for MCP and workers.
- New governance and onboarding docs:
  - `docs/DATA_CLASSIFICATION_POLICY.md`
  - `docs/DEVELOPER_ONBOARDING_GUIDE.md`
  - `docs/API_INTEGRATION_GUIDE.md`
  - `docs/runbooks/protocol_bus_incident_runbook.md`
- Core coverage validation utility:
  - `scripts/check_coverage_thresholds.py`
- Core agent/runtime test suite expansion:
  - `tests/services/test_agent_core_unit.py`
  - targeted branch tests for protocol/runtime, protocol-bus, pod-worker, and audit-worker paths
- Testing policy documentation:
  - `docs/TESTING_QUALITY_GATES.md`
- Qdrant knowledge integration baseline:
  - `services/orchestrator/orchestrator/qdrant_store.py`
  - `tests/services/test_qdrant_store_unit.py`
  - phase evidence in `docs/evidence/phase16_data_system_activation_validation_2026-03-03.md`
- Neo4j optional graph integration baseline:
  - `services/orchestrator/orchestrator/neo4j_store.py`
  - `tests/services/test_neo4j_store_unit.py`
  - phase evidence in `docs/evidence/phase17_neo4j_feature_flag_validation_2026-03-03.md`
- Object-storage retention/legal-hold baseline:
  - `services/orchestrator/orchestrator/object_store.py`
  - `tests/services/test_object_store_unit.py`
  - phase evidence in `docs/evidence/phase18_object_storage_validation_2026-03-03.md`
- Post-Phase-18 planning refresh:
  - `docs/UPDATED_PHASE_PLAN_2026-03-03.md`
- Mission Control live transport baseline:
  - API Gateway SSE endpoint `GET /v1/stream/state` with mission filtering, keepalive, and `Last-Event-ID` resume support
  - frontend EventSource transport integration for mission detail, Protocol Bus, and agent operations views
  - `tests/services/test_api_gateway_live_stream_unit.py`
  - phase evidence in `docs/evidence/phase27_mission_control_live_transport_validation_2026-03-04.md`
- Smelt-cycle runtime reconciliation baseline:
  - deterministic lifecycle checkpoint events `MISSION_GATING` and `MISSION_FUSION`
  - canonical phase mapping policy in `docs/SMELT_CYCLE_RUNTIME_MAPPING_2026-03-04.md`
  - frontend mapping helper/tests in `apps/mission-control/app/lib/smelt-cycle.ts` and `smelt-cycle.test.ts`
  - phase evidence in `docs/evidence/phase28_smelt_cycle_runtime_reconciliation_validation_2026-03-04.md`
- Phase 29 decision package:
  - topology ADR in `docs/ADR_35_AGENT_RUNTIME_TOPOLOGY_2026-03-04.md`
  - security-model ADR in `docs/ADR_SECURITY_MODEL_API_KEY_VS_OIDC_2026-03-04.md`
  - decision validation evidence in `docs/evidence/phase29_topology_and_security_adr_validation_2026-03-04.md`
- Phase 30 ADR execution baseline:
  - gateway auth mode controls (`AUTH_MODE=api_key|hybrid|oidc`) with OIDC bearer validation path for mutation endpoint authorization
  - dedicated topology compose scaffolding profile (`--profile dedicated-agents`)
  - auth-mode regression suite `tests/services/test_api_gateway_auth_mode_unit.py`
  - validation evidence in `docs/evidence/phase30_auth_mode_and_dedicated_profile_validation_2026-03-04.md`
- Phase 31 dedicated-agent binding scheduler enforcement:
  - pod-worker runtime now enforces `AGENT_BINDING` policy for dedicated workers
  - mission agent resolution supports payload fields, payload metadata, and orchestrator mission metadata fallback
  - new metric `pod_worker_binding_skips_total{pod_name,reason}` and `/health` visibility for active bindings
  - regression coverage updates in `tests/services/test_pod_worker_unit.py` and `tests/services/test_runtime_unit.py`
  - validation evidence in `docs/evidence/phase31_dedicated_agent_binding_scheduler_validation_2026-03-04.md`
- Phase 32 optional data-plane observability and SLO controls:
  - added optional adapter metrics for Neo4j/object-storage readiness, operations, and mirror writes
  - added mirror-write telemetry in orchestrator routes for Neo4j/object-storage paths
  - added Prometheus alert rules and Grafana panels for optional data-plane readiness, error-rate, and p95 latency
  - added incident runbook `docs/runbooks/optional_data_plane_incident_runbook.md`
  - validation evidence in `docs/evidence/phase32_optional_data_plane_observability_validation_2026-03-04.md`
- Phase 33 extended data-plane live qualification:
  - added live integration suite `tests/services/test_live_extended_data_plane_integration.py`
  - added skip-safe disruption/recovery qualification flow for temporary Neo4j/MinIO outages
  - added `make test-live-extended` for local execution
  - validation evidence in `docs/evidence/phase33_extended_data_plane_live_qualification_validation_2026-03-04.md`

### Changed
- API Gateway OIDC policy now extends to operator telemetry routes and live stream route:
  - `/v1/operations/*`
  - `/v1/stream/state`
  - new auth controls: `OIDC_OPERATOR_ROLE`, `OIDC_ENFORCE_OPERATOR_ROUTES`
- Production audit coverage expanded to `14/14` checks with compliance evidence mapping control (`GRC-012`).
- Mission Control now imports generated local token CSS and syncs tokens during `dev`/`build`.
- Docker runtime stack rebuilt and validated with Redis TLS port wiring and updated mission-flow enforcement paths.
- Word-doc audit backlog and phase plan documentation updated to mark phase-35 artifact integrity validation complete.
- Makefile now exposes recurring qualification targets:
  - `make oidc-matrix`
  - `make dedicated-canary-trend`
  - `make langgraph-v2-prototype`
- Compose shared service baseline now enforces `security_opt: [no-new-privileges:true]`.

- `.env.example` expanded with Redis password, MCP, MinIO, Milvus, Jaeger, and per-worker service key variables.
- `deploy/docker-compose.yaml` healthchecks migrated from `wget` to runtime-native probes (`python`/`node`) for slim images.
- `scripts/debug_sweep.ps1` expanded to validate MCP (`/health`, `/readyz`, `/metrics`) in addition to core services.
- Worker and MCP shutdown paths hardened for both async and sync Redis client close semantics.
- `docs/DOCUMENTATION_INDEX.md` updated with new operations/compliance docs.
- `Makefile` and `.github/workflows/ci.yml` now enforce 100% coverage for core multi-agent communication/runtime modules while preserving global `>= 80%` coverage.
- `services/orchestrator/orchestrator/storage.py` now applies versioned SQL migrations instead of inline table DDL.
- Added migration unit coverage in `tests/services/test_migrations_unit.py` and updated schema bootstrap tests.
- `.github/workflows/ci.yml` now runs Mission Control `npm run lint` and `npm run test` as part of CI validation.
- `Makefile` now exposes `make test-ui` for Mission Control lint/test execution.
- `README.md` now explicitly distinguishes Mission Control Docker host port (`3100`) from direct Next.js dev port (`3000`).
- Added operational script unit tests in `tests/scripts/test_production_review_audit.py`.
- Added performance-smoke script unit tests in `tests/scripts/test_perf_smoke.py`.
- Added promotion gate unit tests in `tests/scripts/test_promotion_gate.py`.
- `scripts/production_review_audit.py` now includes critical check `REL-001` for release trust controls.
- `scripts/production_review_audit.py` now includes reliability evidence check `PERF-010`.
- `scripts/production_review_audit.py` now includes Mission Control e2e gate check `UI-011`.
- `Makefile` now exposes `make promotion-gate` for local policy evaluation.
- `Makefile` now exposes `make reliability` for sustained-load qualification.
- `Makefile` now exposes `make test-ui-e2e` for Mission Control Playwright execution.
- `.github/workflows/ci.yml` now runs Mission Control Playwright e2e tests with Chromium install.
- Orchestrator internal knowledge endpoints now mirror to and retrieve from Qdrant (with PostgreSQL fallback), and runtime readiness payloads now include Qdrant dependency state.
- `.env.example` and `deploy/docker-compose.yaml` now expose Qdrant runtime controls (`QDRANT_ENABLED`, `QDRANT_COLLECTION`, `QDRANT_VECTOR_SIZE`, `QDRANT_TIMEOUT_SECONDS`, `QDRANT_API_KEY`).
- Orchestrator now supports feature-flagged Neo4j graph mirroring/query paths with readiness reporting, plus gateway route `GET /v1/missions/{mission_id}/knowledge-graph`.
- `.env.example` and `deploy/docker-compose.yaml` now expose `NEO4J_*` runtime controls and optional profiled Neo4j service wiring.
- Orchestrator now supports feature-flagged object-storage audit-artifact mirroring/listing with retention/legal-hold policy metadata and gateway route `GET /v1/missions/{mission_id}/audit-artifacts`.
- `.env.example` and `deploy/docker-compose.yaml` now expose `OBJECT_STORAGE_*` runtime controls; orchestrator requirements now include `boto3` for S3-compatible adapters.
- Canonical planning docs refreshed to align with current baseline and identify next execution phases after optional data-plane activation.
- `deploy/docker-compose.yaml` extended data-plane MinIO image tag updated to a valid release (`RELEASE.2025-09-07T16-13-09Z`) and MinIO healthcheck now uses `curl` (runtime-available) instead of `wget`.
- `Makefile` now exposes `make test-live-extended` for optional Neo4j/MinIO live qualification.
