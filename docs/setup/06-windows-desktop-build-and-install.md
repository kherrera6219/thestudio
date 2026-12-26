# Step 06 — Windows Desktop App

Document number: TS-1.07
Document version: 2.4
Last updated: 2026-12-26
Status: Canonical
Audience: Windows operators and release engineers

`theStudio Console` is the console packaged as a Windows app (Electron with the Next.js
console bundled in) and an NSIS installer, `theStudio-Console-Setup-<version>.exe`. The app
starts and stops the studio's services in Docker Desktop under the Compose project
`thestudio-app`, so it never touches a `thestudio` stack started from the repository or a
theFactory install.

Install and start Docker Desktop (WSL 2, Linux containers) first. How the app works inside
is in [`../ELECTRON_INSTALLER.md`](../ELECTRON_INSTALLER.md).

---

## 1. Build the service images locally

The app runs `ghcr.io/kherrera6219/thestudio-<service>:v<app version>` images. Before it
downloads anything, it looks for images on this PC that were built from the same version and
git commit as the app, so building them from your checkout makes the app run your own code:

```powershell
python scripts/preload_desktop_images.py --build    # or: make desktop-images
```

This labels the images with the version and commit. `make up` and `start_app.bat` do the same.
A plain `docker compose ... build` leaves the commit unknown: the app accepts those images by
version alone, and can't notice when they are out of date.

Build the images and the installer from the same commit, and commit your changes first. The
app refuses images from another commit and tells you to build them again.

## 2. Package the installer

```powershell
npm --prefix apps/mission-control run electron:package
```

This syncs the design tokens, builds the standalone Next.js server, bundles the Electron
main process and preloads, and runs `electron-builder` for Windows. The installer is
written to:

```powershell
Get-Item "apps\mission-control\dist\installers\theStudio-Console-Setup-*.exe"
```

## 3. Install

**Interactive:** run the installer and keep **Only for me** (installs under
`%LOCALAPPDATA%\Programs\theStudio Console\`, no admin prompt). The prerequisites page
checks Docker Desktop and WSL 2.

**Silent, per user:**

```powershell
$setup = (Get-Item "apps\mission-control\dist\installers\theStudio-Console-Setup-*.exe").FullName
Start-Process -FilePath $setup -ArgumentList "/CURRENTUSER /S" -Wait
```

Always pass `/CURRENTUSER` with `/S` from an administrator prompt, or NSIS installs for all
users under `C:\Program Files`.

## 4. Where the app keeps its data

Everything that changes lives outside the install folder, so uninstalling and reinstalling
keeps it:

| Path | What |
|---|---|
| `%APPDATA%\theStudio Console\backend.env` | Settings, database passwords, the image tag and model defaults; refreshed on each start without touching secrets or keys |
| `%APPDATA%\theStudio Console\backend.secrets` | API keys and the studio's own keys, encrypted with your Windows account |
| `%APPDATA%\theStudio Console\tls\` | TLS certificates for PostgreSQL and Redis, made on first start and renewed by the app |
| `%APPDATA%\theStudio Console\embedded-port.json` | The local port of the bundled console (default `47731`) |
| `%APPDATA%\theStudio Console\Logs\` | The app's own logs, never more than 50 MB |
| `%APPDATA%\theStudio Console\notifications.json` | Whether Windows notifications are on, and which were shown |
| Docker volumes of `thestudio-app` | Productions, media, the knowledge stores and the vault |

## 5. Uninstall

Double-click **Uninstall theStudio Console** on the desktop, or use Settings > Apps. Choose
*Keep my data* to reinstall later with everything in place, or *Remove everything* to also
delete the `thestudio-app` volumes, the images and `%APPDATA%\theStudio Console`. Neither
choice touches theFactory.

## 6. Upgrade a local build

```powershell
Stop-Process -Name "theStudio Console" -Force -ErrorAction SilentlyContinue
$uninstaller = "$env:LOCALAPPDATA\Programs\theStudio Console\Uninstall theStudio Console.exe"
if (Test-Path $uninstaller) { Start-Process -FilePath $uninstaller -ArgumentList "/S" -Wait }
python scripts/preload_desktop_images.py --build
npm --prefix apps/mission-control run electron:package
$version = (Get-Content apps\mission-control\package.json | ConvertFrom-Json).version
$setup = (Get-Item "apps\mission-control\dist\installers\theStudio-Console-Setup-$version.exe").FullName
Start-Process -FilePath $setup -ArgumentList "/CURRENTUSER /S" -Wait
```

The silent uninstall keeps `%APPDATA%` and the Docker volumes. On the next start the app
checks Docker Desktop, refreshes `backend.env`, makes TLS certificates if needed and starts
`thestudio-app`. Services left running from an older build are replaced; if a production is
running, the app asks first.

**Next step:** [Step 07 — Checks and troubleshooting](07-verification-gates-and-troubleshooting.md)
