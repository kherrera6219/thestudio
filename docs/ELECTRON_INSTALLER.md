# Windows Installer and Desktop App

Document number: TS-1.11
Document version: 2.11
Last updated: 2026-12-26
Status: Canonical
Audience: Operators, release engineers, and console developers

`theStudio-Console-Setup-<version>.exe` installs **theStudio Console** as a normal
Windows app (app id `com.thestudio.console`). The studio itself (gateway, orchestrator,
render worker, protocol bus, data stores) runs in Docker Desktop; the app starts it,
shows its progress and stays in the tray. Step-by-step build and install instructions are
in [setup/06-windows-desktop-build-and-install.md](setup/06-windows-desktop-build-and-install.md).

## Behaviour

| Topic | Behaviour |
|---|---|
| Closing the window | The app keeps running in the tray, so a running production is never interrupted. |
| Docker Desktop | The installer and the app check for Docker Desktop and WSL 2, explain what is missing and link to Docker's installer. theStudio never installs third-party software. |
| Start with Windows | Off by default. Opt in on the installer's finish page or in the tray menu; it starts hidden in the tray. |
| Backend images | A release runs exactly the images it was tested with, by their fingerprint (sha256 digest), pulled on first launch. An app built from source uses the images built with it. |
| Updates | The app tells when there is a new version and asks before it downloads and before it installs. See [Updates](#updates-and-the-way-back). |
| App and services out of step | When the running services are from another version or build than the app, the app replaces them (see below). |
| Uninstall | Keeps data by default. *Remove my data* is a separate, confirmed choice, and even that keeps the backups unless their own box is ticked. |

## What the user sees

**Install.** A per-user install by default (no UAC). It puts two icons on the desktop,
*theStudio Console* and *Uninstall theStudio Console*. The finish page offers *Launch
theStudio Console now* and *Start theStudio when Windows starts (runs in the tray)*.

**First launch.** A status window walks through:

| Step | What happens |
|---|---|
| Check Docker Desktop | Detects Docker and WSL 2 and guides the user if either is missing. |
| Prepare configuration | First run: the AI-provider key wizard, then a private `backend.env` with fresh 32-byte secrets. On Windows the API keys move to `backend.secrets`, encrypted with the Windows account. After an update: new settings are added and retired ones taken out, with a copy of the old files. Every run: TLS certificates, the image tag and release model defaults are refreshed without touching secrets or keys. |
| Download studio images | Pulls the five theStudio images (`orchestrator`, `api-gateway`, `protocol-bus-mcp`, `render-worker`, `mission-control`; `dashboard` too when `COMPOSE_PROFILES` in `backend.env` names it) unless images of the same build are on the PC; Compose pulls the data-service images on start. |
| Start services | `docker compose up -d --no-build` as Compose project **`thestudio-app`**, so it never shares containers, volumes or networks with a developer checkout (`thestudio`) or with theFactory. |
| Wait for services | Polls health until the stack is ready, removes the containers of optional services that an older version always ran (Jaeger and the status page) unless `COMPOSE_PROFILES` asks for them, then opens the console. |

**After an update.** The app compares its version and git commit with the gateway's
`GET /readyz` answer (`version`, `build`). Services of another version, of another commit when
both commits are known, or from before 2.4.0 (which don't say) are replaced through the same
steps as a first launch. Volumes are never touched. If a production is running, or the app
can't tell, it asks first: *Later* keeps the older services until *Start studio* in the tray
or the next launch. If the services still differ after the start, the app warns once and
carries on. A safety copy is made first: see [Updates](#updates-and-the-way-back).

App data and logs live in `%APPDATA%\theStudio Console`. `Logs\factory.log` holds what the app
did, `Logs\console-server.log` what its built-in console server printed. Each has up to four files of
5 MB (`factory.1.log` is the one before), so all logs together stay under 50 MB, also after a
crash and with the endless log of an older version. Keys, passwords, email addresses and the
Windows user name in folders are masked before a line is written (`electron/app-log.ts`,
`redact.ts`). The containers' logs are limited to three files of 10 MB each.
The PostgreSQL and Redis TLS certificates are in its `tls` folder, passed to Compose as
`FACTORY_POSTGRES_CERTS` and `FACTORY_REDIS_CERTS`, so nothing is written to the install
folder. If the console page fails to load or crashes, the app records the incident in
`Diagnostics\crash-report.json` and offers to reload.
The embedded console server listens on `localhost:47731`.

**Certificates.** They last 825 days and renew by themselves 60 days before the end
(`electron/tls-renewal.ts`): five minutes after a start or within the hour, when no production is
being worked on; in the last 7 days also when one is. First every service learns to trust the new
certificates (the orchestrator, gateway and protocol bus restart, which takes about a minute),
then PostgreSQL and Redis load them without a restart, and a new connection has to work. If it does not,
the old ones go back and the app tries again the next day. If the PC stops half way, the next
start goes on. Certificates that ended while the PC was off are replaced before the services start.

**Notifications.** Windows tells the person once about a stopped service, a nearly full disk, a
failed job, an old backup and a spending cap that is nearly used; again only after it was over
(`electron/notifier.ts`). A click opens the page for it. Nothing is told while the studio starts,
stops or updates, or when the person stopped it. **Settings → Windows notifications** switches
them off. What was told is in `notifications.json`.

**Support file.** **Settings → Support file** saves one zip with the downloads and shows what is
in it: versions, services, health checks, database and provider numbers, settings, the last crash
and recent log lines. It is built only from what is known to be harmless, never by searching for
what is not (`electron/support-file.ts`, `support-log.ts`), and it works with the services or
Docker away. A new log line of the app appears in it only once its form is in `support-log.ts`.
Nothing is sent.

**Every day.** The tray shows the stack's state, polled every 15 s, and offers: *Open
theStudio Console*, *New Production*, *Screening*, *Show studio status*, *Start studio*,
*Stop studio*, *Open logs folder*, *Start with Windows*, *Quit (studio keeps running)* and
*Quit and stop studio*. *Studio reconnecting…* means that the services run but their database
or Redis does not answer right now; *Start studio* starts what is missing. Stopping gives a
running shoot up to 45 seconds to end; the production page then offers to carry on.

**Exports.** *Export production* asks where to save first and writes the zip straight there, so a
long film does not need its size twice on the disk. A download that breaks off leaves no file.

**Videos.** *Save video* and *Open in my player* fetch the file through the embedded console
server (`electron/video-files.ts`). The page can only name a production and an asset, and only
MP4, MOV and WebM files are written. Copies opened in a player are in
`%TEMP%\theStudio playback` and are cleared at the next start.

**Uninstall.** Use the desktop or Start-menu uninstall icon, or Settings > Apps. The data page offers *Keep my data (recommended)*, which removes the
containers and keeps productions, media, settings and the vault for a reinstall, or
*Remove my data*, which also deletes the volumes, images and settings after a second warning. The
backups in `output\backups` stay even then, and a reinstall lists them again, unless you tick
*Delete my backups on this PC too*. A second copy on another drive is never touched. A silent
uninstall (`/S`) keeps everything. For a test PC, `/S /REMOVEDATA` removes the data and keeps the
backups, and `/S /REMOVEDATA /REMOVEBACKUPS` removes those too.

## Updates and the way back

**Finding one.** Once a day the installed app reads one public file on GitHub, `update.json` of the
newest finished release. The request carries nothing about the person, the PC or the version.
**Settings → Updates** switches it off, and then no request is made. Without a connection the app
stays quiet. A release candidate is never offered.

**Knowing that it is genuine.** The file is signed with the owner's Ed25519 key, and the app holds
the public half (`electron/update-keys.json`). The signature covers product, channel, version, and
the installer's size and sha256. A changed file, an older version offered as new and a file for
another product or channel are refused. The installer is checked after the download and again right
before it runs. As long as `update-keys.json` holds no key, the app only tells about a new version and links to
the release page. **This is so today:** see [the owner's steps](#the-update-key).

**Updating the services** (`electron/upgrade.ts`), at the first start of the new app:

1. The new images are downloaded. The older services keep running until that is done.
2. The older version's Compose files, settings, keys and images are kept in `upgrade\safety`.
3. The services stop, and the database is copied to a second one beside it
   (`ulr_before_update_<time>`). If the disk is too full for that, nothing changes and the older
   services run on.
4. The new services start and bring the data up to date. When they are healthy, the update is done.
   The copy is removed by the next update that works, or after 14 days.
5. When they are not, the older version comes back with its settings, images and data. Spending, the
   activity log and new productions from the time in between are carried over where the older
   version can hold them; the changed database stays as `ulr_failed_update_<time>`.

`upgrade\state.json` records how far it got. After a power cut the next start goes on, or goes back
after three tries. If even going back fails, the app stops, deletes nothing, and says where the
copies are and what to do.

**Going back by hand.** After an update that failed, the new app runs the older services and offers
*Try the update again* or *Put the older app back*.

**What it can't do:**

- It can't replace the desktop program itself. The person runs the older installer, which is kept in
  `upgrade\good\installer.exe`; the app offers to start it.
- The new app with older services is a stopgap: some pages may not work.
- The version before the first one with this feature kept nothing. The installer copies its files to
  `upgrade\installed`, but only when it installs over that version. After an uninstall there is
  nothing to copy, and then going back restores the data only.
- A production that was changed in the new version and is in both databases keeps its older state;
  the app says how many. The changed one is in `ulr_failed_update_<time>`.
- Media files are not copied: no version so far changes them. A release that changes how Redis or the
  media store keep their files needs its own way back.

## How it works

| Piece | File |
|---|---|
| Stack contract shared by the app and the uninstaller (project name, compose arguments, image list, progress bands) | `apps/mission-control/electron/factory-stack.ts` |
| Which services and images belong to this build of the app | `apps/mission-control/electron/stack-version.ts` |
| Image fingerprints of a release | `deploy/image-manifest.json` (made by `scripts/image_manifest.py`), `apps/mission-control/electron/image-manifest.ts` |
| Update of the services, and the way back | `apps/mission-control/electron/upgrade.ts`, with `upgrade-steps.ts`, `upgrade-database.ts`, `upgrade-files.ts` and `upgrade-words.ts` |
| Finding and checking a new version | `apps/mission-control/electron/updater.ts`, `update-feed.ts`; signed by `scripts/update_feed.mjs` |
| Uninstall helper, run under plain Node (`ELECTRON_RUN_AS_NODE=1`) | `apps/mission-control/electron/maintenance.ts` |
| Startup, tray, single instance, Start with Windows | `apps/mission-control/electron/main.ts`, `tray.ts` |
| Status window | `apps/mission-control/electron/starting.html`, `starting-preload.ts` |
| `.env` refresh that keeps secrets | `apps/mission-control/electron/env-generator.ts` |
| NSIS pages and hooks | `apps/mission-control/build/installer.nsh` |
| Image overlay for installed stacks | `deploy/docker-compose.installer.yaml` |
| Image publishing and labels | `.github/workflows/release.yml`, `scripts/release_plan.py`, `scripts/publish_release.py` |
| Check of the installer on Windows | `.github/workflows/windows-installer.yml`, `scripts/check_windows_installer.py` |
| One version number everywhere | `scripts/sync_version.py` (source: `pyproject.toml`) |

Guarded by tests:

- The installed app always passes `--project-name thestudio-app`, so an uninstall's
  `down --volumes` can't touch a developer's stack.
- The app id, product name, autostart value and Compose project are theStudio's in every
  file that uses them, and the app never reuses an image named for theFactory.
- The default host ports in `.env.example` match Compose and don't repeat.
- Nothing is built from source on a user's machine
  (`test_installer_overlay_replaces_every_build_context`), and every image the app pulls
  is published by the release (`test_release_publishes_every_image_the_installed_app_pulls`).
- Keeping data keeps the key to it: `backend.env` holds the passwords for the kept
  volumes and `backend.secrets` the vault key, so the default uninstall keeps both.
- Every start gives a missing or default service password a random value
  (`electron/service-passwords.ts`), so an older install also gets the password for the studio's
  limited database account. An existing database takes over its password when its container
  starts (`deploy/postgres/owner-password.sh`), so stopping half way is harmless.
- No API key is stored as plain text on Windows. `electron/secrets.ts` moves AI provider
  keys, the admin and vault keys, signing secrets and tokens from `backend.env` to
  `backend.secrets`, which only the same Windows account on the same PC can open, and hands
  them to Docker through the environment. Older installs are moved over at the next start.
  Database, Redis and object store passwords stay in `backend.env`: Docker and the
  uninstaller need them there, and they open only ports on this PC. If Windows can't open `backend.secrets`,
  it is kept as `backend.secrets.locked-<time>` and keys must be entered again.
- An update never loses a setting (`electron/settings-upgrade.ts`): passwords and own changes stay,
  the old files are kept as `backend.env.before-<version>` and `backend.secrets.before-<version>`,
  and each file is replaced in one step. If that fails, the app says so and starts with the old
  file. To go back to the older app, put the copies back first. The upgrade is tested with the
  files of 2.3.0 and 2.4.0 (`tests/fixtures/installed/`).
- The services run with `ENVIRONMENT=desktop`: weak or unusable settings are reported in Settings,
  never a reason not to start.
- Every `docker` question has a time limit, so a stuck Docker shows an error, not an endless wait.
- The desktop functions answer only the console's own page, and pages can't use the camera,
  microphone or location.
- The embedded server is protected by a per-launch `MISSION_CONTROL_DESKTOP_TOKEN` sent as
  `X-Desktop-Auth`; the proxy also refuses non-loopback `Host` headers and cross-site
  requests.

## Versions and builds

`pyproject.toml` holds the version. `python scripts/sync_version.py --set X.Y.Z` writes it to
the console, the services and Compose; then run `python scripts/export_openapi.py` and
`npm run gen:api`. CI runs `sync_version.py --check`, and a release also needs the tag to be
`v` + that version.

Every image has the labels `org.opencontainers.image.version` and
`org.opencontainers.image.revision` (build args `APP_VERSION` and `APP_COMMIT`), and the app
keeps its commit in `build-info.json`.

**A release** carries `deploy/image-manifest.json`: the sha256 digest of every image it runs, its own
and PostgreSQL, Redis and the others. Docker is asked for those digests, so an older or changed image
under the same tag is not used, and the right one is downloaded. The list's own sha256 is in
`build-info.json`; a changed or missing list stops the start.

**An app built from source** has no such list, and **Settings → Updates** says so. An image on the PC is used only when its version is the
app's, and its commit too when both are known. Images without labels are not used. An unknown
commit is accepted, and changes that are not committed don't show in either.

To run local images whatever their labels say, set `STUDIO_USE_LOCAL_IMAGES=1` in the
environment the app starts from. This is for developers.

## Releasing

1. Set the version (above) and merge it. Make a signed tag on `main` with `git tag -s`: `vX.Y.Z` for
   a finished version, `vX.Y.Z-rc.N` for a release candidate. The version in the code is the tag
   without the `v`. GitHub must know the signing key (GitHub → Settings → SSH and GPG keys → New signing key).
2. `release.yml` then does this, and stops at the first thing that is wrong:
   1. checks the tag (`verify_release_tag.sh`) and what it may publish (`release_plan.py`);
   2. runs the unit tests, the security scans, the qualification and the live stack gate;
   3. builds, scans and signs the six images and uploads them **without a name**;
   4. writes the list of image digests and builds the installer with it;
   5. installs, starts, updates and uninstalls that installer on Windows (`windows-installer.yml`);
   6. publishes, as the last step (`publish_release.py`): a draft with the files, the tag on each
      image, the release itself, and for the newest finished version the image tag `latest`.
3. Go through [WINDOWS_RELEASE_CHECKLIST.md](WINDOWS_RELEASE_CHECKLIST.md) on a real PC with the
   release candidate, before you tag the finished version.
4. One time per package, the owner makes each `thestudio-*` package **public** (GitHub →
   Packages → package → Settings → Change visibility). Until then a first launch fails at
   *Download studio images* with a 403 in the log.
5. Code signing: add `CSC_LINK` and `CSC_KEY_PASSWORD` for an Authenticode certificate.
   Unsigned installers work, but SmartScreen warns about an unknown publisher.

A candidate is a pre-release on GitHub. It never becomes the newest release, never moves `latest`
and gets no update notice. The same holds for a repair of an older version, such as v2.4.1 after
v2.5.0, which is a full release but not the newest. A published tag is never published again.
If a run stops while it publishes, use *Re-run failed jobs*.

### The update key

Only the owner can do this, once, on the own PC. Until then the app tells about updates and links to
the page.

1. `node scripts/update_feed.mjs new-key C:\safe-place\thestudio-update-key.pem` (choose a folder
   outside the repository). It writes the secret key there and adds the public key to
   `apps/mission-control/electron/update-keys.json`.
2. Keep a copy of the `.pem` file offline. Never commit it. Whoever has it can sign an update.
3. GitHub → Settings → Environments → `production` → Add secret `UPDATE_SIGNING_KEY`, with the whole
   text of the file.
4. Commit `update-keys.json`. The first release with it still has to be installed by hand; that app
   can install the ones after it.

To change the key, run step 1 again with a new file and release once **with the old secret**, so that
apps learn the new key. Then replace the secret. If the key is lost, apps refuse new notices and
people install the next version by hand. If it is stolen, take its public key out of the list, release,
and tell people to install that version by hand.

## Testing

- `npx vitest run electron`: the app's start, update and quit (`main.ts`, with Electron and Docker replaced), stack contract,
  build matching, maintenance helper, env refresh, tray, logs, support file, notifications, certificates. `tls-renewal.live.test.ts` renews them
  under a real PostgreSQL, PgBouncer and Redis, and is skipped where those are not installed.
- `pytest tests/services/test_installer_overlay.py`: overlay and release coverage.
- `npm run electron:package` builds `dist/installers/theStudio-Console-Setup-<v>.exe`;
  NSIS warnings are errors.
- `pytest tests/services/test_desktop_upgrade.py`: updates that work, break, run out of disk or lose
  power, against a real PostgreSQL with a stand-in for `docker`.
- `pytest tests/scripts/test_release_workflow.py`: release candidates, the order of publishing, the
  signed notice.
- **Actions → Windows Installer → Run workflow** builds the installer from a branch and runs
  `scripts/check_windows_installer.py` on Windows: files, shortcuts, registry, kept data, removed data.
  On Linux: `--wine PREFIX`, with a display and without Wine's empty `powershell.exe`.
- The part with Docker: [WINDOWS_RELEASE_CHECKLIST.md](WINDOWS_RELEASE_CHECKLIST.md).
- With newer npm, `npm ci` skips Electron's install script; run
  `node node_modules/electron/install.js` before packaging.

theFactory's installer history (decisions, verification record and the defects fixed
while installing) is in
`docs/archive/factory-era/ELECTRON_INSTALLER_FACTORY_2026-12-12.md`
in git history ([how to read it](DOCUMENTATION_INDEX.md#documents-that-left-the-tree)).
