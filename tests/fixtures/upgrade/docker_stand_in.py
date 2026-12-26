#!/usr/bin/env -S python3 -I -S
"""A stand-in for ``docker`` that runs the desktop app's update against a real PostgreSQL.

It keeps images and containers in ``world.json``. ``compose exec postgres`` runs the command on
this machine with the test server's address. Starting the orchestrator container applies the
migrations of its version for real, and then the studio is ready, unless that version is broken.

``FAKE_KILL`` names a part of a command: when it comes by, the app is killed there, before the
command (or after it with a ``+`` in front), as when the power goes. It happens once.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

HOME = Path(os.environ["FAKE_DOCKER"])
WORLD = HOME / "world.json"
APP = {"orchestrator", "api-gateway"}


def main(args: list[str]) -> int:
    line = " ".join(args)
    with (HOME / "calls.log").open("a", encoding="utf-8") as calls:
        calls.write(line.replace("\n", " ") + "\n")
    kill = os.environ.get("FAKE_KILL", "")
    done = HOME / "killed"
    hit = bool(kill) and not done.exists() and kill.removeprefix("+") in line
    if hit and not kill.startswith("+"):
        done.touch()
        os.kill(os.getppid(), signal.SIGKILL)
        return 1
    world = json.loads(WORLD.read_text(encoding="utf-8"))
    code = run(world, args)
    WORLD.write_text(json.dumps(world, indent=1), encoding="utf-8")
    if hit:
        done.touch()
        os.kill(os.getppid(), signal.SIGKILL)
    return code


def run(world: dict, args: list[str]) -> int:
    containers = world["containers"]
    match args:
        case ["ps", *_]:
            print("\n".join(containers))
        case ["inspect", "--format", _, *ids]:
            for key in ids:
                box = containers[key]
                labels = {"com.docker.compose.service": box["service"], **box["labels"]}
                print(key, box["image"], json.dumps(labels))
        case ["tag", source, target]:
            world["tags"][target] = world["tags"].get(source, source)
        case ["stop", "-t", _, *ids]:
            for key in ids:
                containers[key]["running"] = False
            (HOME / "ready.json").unlink(missing_ok=True)
            return 0
        case ["start", *ids]:
            for key in ids:
                containers[key]["running"] = True
            refresh(world)
        case ["compose", *rest]:
            return compose(world, rest)
        case _:
            print(f"the stand-in does not know: {args}", file=sys.stderr)
            return 64
    return 0


def compose(world: dict, args: list[str]) -> int:
    files = [Path(args[n + 1]) for n, arg in enumerate(args) if arg == "-f"][:3]
    for file in files:
        if not file.is_file():
            print(f"no such file: {file}", file=sys.stderr)
            return 14
    env = dict(
        line.split("=", 1)
        for line in Path(args[args.index("--env-file") + 1]).read_text().splitlines()
        if "=" in line
    )
    if "exec" in args:
        return execute(world, args[args.index("postgres") + 1 :])
    if "up" not in args:
        return 64
    only = ["postgres"] if args[-1] == "postgres" else ["postgres", *sorted(APP)]
    images = {s: f"registry/thestudio-{s}:{env['FACTORY_IMAGE_TAG']}" for s in APP}
    for file in files[2:]:
        named = json.loads(file.read_text())["services"]
        images |= {s: v["image"] for s, v in named.items()}
    for service in only:
        have = next(
            (k for k, box in world["containers"].items() if box["service"] == service), None
        )
        if have and "--no-recreate" in args:
            world["containers"][have]["running"] = True
            continue
        image = "sha256:postgres"
        if service in APP:
            image = world["tags"].get(images[service], "")
            if image not in world["images"]:
                print(f"no such image: {images[service]}", file=sys.stderr)
                return 1
        world["containers"].pop(have, None)
        world["made"] += 1
        world["containers"][f"{world['made']:064x}"] = {
            "service": service,
            "image": image,
            "labels": world["images"].get(image, {}),
            "running": True,
            "env": env,
        }
    refresh(world)
    return 0


def execute(world: dict, command: list[str]) -> int:
    if not any(b["service"] == "postgres" and b["running"] for b in world["containers"].values()):
        print("service postgres is not running", file=sys.stderr)
        return 1
    if command[0] == "pg_isready":
        return 0
    env = {**os.environ, "PGDATA": str(HOME), "POSTGRES_USER": os.environ["PGUSER"]}
    return subprocess.run(command, env=env, check=False).returncode


def refresh(world: dict) -> None:
    """Whether the studio is ready, and what its orchestrator does to the data when it starts."""
    boxes = {box["service"]: box for box in world["containers"].values() if box["running"]}
    ready = HOME / "ready.json"
    ready.unlink(missing_ok=True)
    if not {"postgres", *APP} <= set(boxes):
        return
    version = boxes["orchestrator"]["labels"]["org.opencontainers.image.version"]
    started = subprocess.run(
        [sys.executable, os.environ["FAKE_STUDIO"], version], check=False, capture_output=True
    )
    with (HOME / "studio.log").open("ab") as log:
        log.write(started.stdout + started.stderr)
    if started.returncode == 0:
        ready.write_text(json.dumps({"version": version}), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
