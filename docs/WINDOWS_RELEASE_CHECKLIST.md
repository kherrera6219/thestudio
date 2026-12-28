# Windows Release Checklist

Document number: TS-1.14
Document version: 2.0
Last updated: 2026-12-26
Status: Canonical
Audience: Release owners

The Windows Installer workflow checks installing, updating and uninstalling. Its machines can't run
the studio's Linux containers, so this list covers the rest on a real PC. Go through it with the
release candidate, before the finished version is tagged. It takes about an hour, most of it waiting
for downloads.

You need a Windows 10 or 11 PC with Docker Desktop, 30 GB of free disk space, and the installers of
the released version and the candidate. Use a PC, or a Windows account, whose productions you can
afford to lose. **On the PC with your real films, do only part B, and make a backup first**
(**Settings → Backups → Back up now**, with a second copy on another drive).

## A. A new install

1. Install the candidate and start it. Without Docker Desktop running it says what is missing.
2. Start Docker Desktop. The app goes on by itself, asks for a key and downloads the services.
3. **Settings → Updates** says *A release* and the right version.
4. Make a short production with sample media and play the finished film.
5. Restart the PC. The studio starts again and the film is there.

## B. An update

1. Install the released version, make a production with sample media, and note what it cost.
2. Install the candidate over it. **Don't uninstall first.**
3. Start it. The status window says that it copies the data. Then the production, its film, the costs and
   the activity log are all there.
4. In PowerShell, `docker images --digests` shows the images of the release by digest.

## C. An update that fails

Not on the PC with your real films.

1. Install the released version again on a clean account and make a production, as in B1.
2. Install the candidate and start it. As soon as the status window waits for the services, run
   `docker stop thestudio-app-orchestrator-1` in PowerShell, so that they never become ready.
3. Wait: the app gives up after 20 minutes. It says that the update did not work and that the older
   version runs again. The production, the costs and the activity log are there.
4. Start the app again and choose *Try the update again*. It works.
5. Once more from step 1, and switch the PC off while the status window copies the data or starts the
   services. After the start the app goes on or goes back, and nothing is missing.

## D. Finding an update

Only once the update key exists ([ELECTRON_INSTALLER.md](ELECTRON_INSTALLER.md#the-update-key)).

1. With the released version: **Settings → Updates → Check now**. It does not offer the candidate.
2. After the finished version is out: the app offers it, asks before the download and again before it
   installs.
3. Switch the check off, disconnect the network and restart: no message about updates.

## E. Uninstall

1. Uninstall with *Keep my data*, install again: everything is there.
2. Uninstall with *Remove my data* and leave the box about backups empty. `output\backups` in
   `%APPDATA%\theStudio Console` is still there, and `docker volume ls` shows no `thestudio-app` volumes.

## Record

Add a line for every pass, also for one that failed. Name the problem's issue in *Notes*.

| Date | Version | Windows and Docker Desktop | A | B | C | D | E | By | Notes |
|---|---|---|---|---|---|---|---|---|---|
| | | | | | | | | | Not done yet |
