"""Install, start, update and uninstall the Windows app without a window, and check what is left.

Runs on a Windows PC *without* theStudio: it refuses when the app or its data is there, because
it ends with an uninstall that removes everything.

    python scripts/check_windows_installer.py theStudio-Console-Setup-2.5.0.exe \
        --previous theStudio-Console-Setup-2.4.0.exe

``--wine PREFIX`` runs it on Linux with Wine, for work on the installer itself. Starting the app
is left out there. The part with Docker needs a real PC: docs/WINDOWS_RELEASE_CHECKLIST.md.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

NAME: Final = "theStudio Console"
UNINSTALL_KEY: Final = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall"
RUN_KEY: Final = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART: Final = "com.thestudio.console"
WAIT_SECONDS: Final = 300
RUNS_SECONDS: Final = 30
# What a person who used the app has in its data folder.
SETTINGS: Final = {"backend.env": "POSTGRES_PASSWORD=x\n", "backend.secrets": "locked"}
BACKUP: Final = "output/backups/2026-12-26/manifest.json"
OTHER: Final = "output/exports/film.zip"
# Up to 2.4.0 the console's web server kept pages in the program folder, under such names.
PAGE_CACHE: Final = "resources/app.asar.unpacked/.next/standalone/.next/server/route-cache"
LONGEST_PATH: Final = 260


class CheckError(AssertionError):
    """What is wrong with the installer, in words."""


def need(condition: object, problem: str) -> None:
    if not condition:
        raise CheckError(problem)


class Pc:
    """The Windows user account the installer runs in."""

    def __init__(self, wine: Path | None = None) -> None:
        self.wine = wine
        if wine:
            [self.home] = [p for p in (wine / "drive_c/users").iterdir() if p.name != "Public"]
            roaming, local = self.home / "AppData/Roaming", self.home / "AppData/Local"
        else:
            self.home = Path(os.environ["USERPROFILE"])
            roaming, local = Path(os.environ["APPDATA"]), Path(os.environ["LOCALAPPDATA"])
        self.app = local / "Programs" / NAME
        self.kept_installer = local / "mission-control-updater" / "installer.exe"
        self.data = roaming / NAME
        self.shortcuts = [
            self.home / "Desktop" / f"{NAME}.lnk",
            self.home / "Desktop" / f"Uninstall {NAME}.lnk",
            roaming / "Microsoft/Windows/Start Menu/Programs" / f"{NAME}.lnk",
        ]

    def run(self, *command: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        if self.wine:
            command = ("wine", *command)
            env |= {"WINEPREFIX": str(self.wine), "WINEDEBUG": "-all"}
        return subprocess.run(
            command, env=env, capture_output=True, text=True, errors="replace",
            timeout=WAIT_SECONDS, check=False,
        )  # fmt: skip

    def registered(self) -> dict[str, str]:
        """The app's entry in Windows' list of apps, empty when there is none."""
        listed = self.run("reg", "query", UNINSTALL_KEY, "/s").stdout.replace("\r", "")
        for block in re.split(r"\n(?=HKEY_)", listed):
            values = dict(re.findall(r"^\s+(\w+)\s+REG_\w+\s+(.*?)\s*$", block, re.MULTILINE))
            if values.get("DisplayName") == NAME:
                return values
        return {}

    def autostarts(self) -> bool:
        return self.run("reg", "query", RUN_KEY, "/v", AUTOSTART).returncode == 0

    def wait(self, done: Callable[[], bool], problem: str) -> None:
        until = time.monotonic() + WAIT_SECONDS
        while not done():
            need(time.monotonic() < until, problem)
            time.sleep(2)


def version_of(installer: Path) -> str:
    match = re.fullmatch(
        r"theStudio-Console-Setup-(\d+\.\d+\.\d+(?:-rc\.\d+)?)\.exe", installer.name
    )
    need(match, f"{installer.name} is not named like an installer of theStudio")
    assert match is not None
    return match[1]


def install(pc: Pc, installer: Path) -> None:
    version = version_of(installer)
    done = pc.run(str(installer), "/S", "/currentuser")
    need(done.returncode == 0, f"the installer of {version} ended with code {done.returncode}")
    pc.wait(
        lambda: pc.registered().get("DisplayVersion") == version,
        f"{version} is not in the list of apps",
    )
    entry = pc.registered()
    need(NAME in entry.get("UninstallString", ""), "the list of apps does not know the uninstaller")
    for file in (
        f"{NAME}.exe",
        f"Uninstall {NAME}.exe",
        "resources/app.asar",
        "resources/.env.example",
        "resources/deploy/docker-compose.yaml",
        "resources/deploy/docker-compose.installer.yaml",
        "resources/maintenance/maintenance.js",
    ):
        need((pc.app / file).is_file(), f"{version} did not install {file}")
    for shortcut in pc.shortcuts:
        need(shortcut.is_file(), f"{version} made no shortcut {shortcut}")


def start(pc: Pc) -> None:
    """Starts the app. Without Docker it says so and waits; it must not crash."""
    log = pc.data / "Logs" / "factory.log"
    log.unlink(missing_ok=True)
    app = subprocess.Popen([str(pc.app / f"{NAME}.exe")])
    try:
        time.sleep(RUNS_SECONDS)
        need(app.poll() is None, f"the app closed itself with code {app.returncode}")
        need(log.is_file(), f"the app wrote no log at {log}")
        print("".join(f"    {line}\n" for line in log.read_text("utf-8").splitlines()[-10:]))
    finally:
        subprocess.run(
            ["taskkill", "/F", "/T", "/IM", f"{NAME}.exe"], capture_output=True, check=False
        )
    time.sleep(5)


def use(pc: Pc) -> None:
    """What the person made and set."""
    for name, text in {**SETTINGS, BACKUP: "{}", OTHER: "a film"}.items():
        file = pc.data / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    pc.run("reg", "add", RUN_KEY, "/v", AUTOSTART, "/d", "app --hidden", "/f")


def keep_pages(pc: Pc) -> None:
    """Pages in the program folder with a path that is too long for the installer's own means."""
    folder = pc.app / PAGE_CACHE / "APP_PAGE" / ("a" * 64) / "$" / "detail.segments"
    file = folder / ("b" * (LONGEST_PATH + 20 - len(str(folder)))) / "__PAGE__.segment.rsc"
    long = file if pc.wine else Path(rf"\\?\{file}")
    long.parent.mkdir(parents=True)
    long.write_text("a page", encoding="utf-8")


def needs_data(pc: Pc, after: str) -> None:
    for name, text in {**SETTINGS, BACKUP: "{}", OTHER: "a film"}.items():
        file = pc.data / name
        need(file.is_file() and file.read_text("utf-8") == text, f"{after} lost {name}")


def uninstall(pc: Pc, *options: str) -> None:
    pc.run(str(pc.app / f"Uninstall {NAME}.exe"), "/S", "/currentuser", *options)
    # It goes on in a copy of itself after the first program has ended.
    pc.wait(lambda: not pc.registered() and not pc.app.exists(), "the uninstall left the app")
    left = [str(file) for file in (*pc.shortcuts, pc.kept_installer) if file.exists()]
    need(not left, f"the uninstall left {', '.join(left)}")
    need(not pc.autostarts(), "the uninstall left the start with Windows")


def check(pc: Pc, installer: Path, previous: Path, manifest: Path | None, *, starts: bool) -> None:
    need(
        not (pc.registered() or pc.app.exists() or pc.data.exists()),
        "theStudio is on this PC. This check ends by removing everything, so it does not run here.",
    )

    def step(text: str) -> None:
        print(f"- {text}", flush=True)

    step(f"install {version_of(previous)}")
    install(pc, previous)
    if starts:
        step("start it")
        start(pc)
    use(pc)
    (pc.app / "resources" / "of-the-older-version.txt").write_text("old", encoding="utf-8")

    keep_pages(pc)

    step(f"update to {version_of(installer)}")
    install(pc, installer)
    needs_data(pc, "the update")
    need(pc.autostarts(), "the update switched off the start with Windows")
    need(
        not (pc.app / "resources" / "of-the-older-version.txt").exists(),
        "the update left files of the older version",
    )
    need(not (pc.app / PAGE_CACHE).exists(), "the update left the pages of the older version")
    upgrade = pc.data / "upgrade"
    need(
        (upgrade / "good" / "build.json").is_file()
        or (upgrade / "installed" / "version.txt").read_text("utf-8") == version_of(previous),
        "the update kept nothing to go back to",
    )
    if manifest:
        inside = pc.app / "resources" / "deploy" / "image-manifest.json"
        need(
            inside.is_file() and inside.read_bytes() == manifest.read_bytes(),
            "the installed app does not have the image fingerprints of this release",
        )
    if starts:
        step("start the new version")
        start(pc)
        for name in (BACKUP, OTHER):
            need((pc.data / name).is_file(), f"the first start after the update lost {name}")
        use(pc)  # the app may have brought its settings up to date

        need(not (pc.app / PAGE_CACHE).exists(), "the app writes pages into the program folder")

    keep_pages(pc)
    step("uninstall, and keep the data")
    uninstall(pc)
    needs_data(pc, "an uninstall that keeps the data")

    step("install again, then uninstall and remove the data")
    install(pc, installer)
    needs_data(pc, "installing again")
    uninstall(pc, "/REMOVEDATA")
    left = [file.relative_to(pc.data).as_posix() for file in pc.data.rglob("*") if file.is_file()]
    need(left == [BACKUP], f"removing the data must leave the backups and nothing else, not {left}")

    step("install again, then remove the backups too")
    install(pc, installer)
    uninstall(pc, "/REMOVEDATA", "/REMOVEBACKUPS")
    need(not pc.data.exists(), f"{pc.data} is still there")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the Windows installer from end to end.")
    parser.add_argument("installer", type=Path)
    parser.add_argument("--previous", type=Path, help="the version to update from")
    parser.add_argument("--manifest", type=Path, help="the image list a release must contain")
    parser.add_argument("--wine", type=Path, metavar="PREFIX", help="use Wine, without the start")
    args = parser.parse_args(argv)
    installer = args.installer.resolve()
    previous = (args.previous or args.installer).resolve()
    if not args.previous:
        print("::warning::no older version given: the update is tried with the same version")
    if sys.platform != "win32" and not args.wine:
        parser.error("this needs Windows, or --wine")
    try:
        check(Pc(args.wine), installer, previous, args.manifest, starts=not args.wine)
    except CheckError as error:
        print(f"::error::{error}")
        return 1
    print("The installer works.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
