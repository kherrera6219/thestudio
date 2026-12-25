"""Stop theStudio stack and clear lingering local port bindings.

**Volumes are preserved by default.** This script previously ran
``docker compose down -v`` unconditionally, which removes every named volume —
``postgres-data``, ``redis-data``,
``object-store-data``, and ``mission-control-vault``. That meant an
ordinary "stop the app" destroyed the production database, every knowledge store,
and the operator's stored provider credentials. It wiped the database at least
once in practice (2026-06-30), which is how the behaviour was discovered.

Pass ``--wipe-volumes`` to opt in to the destructive teardown. This mirrors the
dry-run-by-default convention already applied to every other destructive script
in this repository.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
import time


def run_cmd(cmd):
    try:
        # Using subprocess.run for better control
        args = shlex.split(cmd) if isinstance(cmd, str) else list(cmd)
        result = subprocess.run(args, shell=False, capture_output=True, text=True)  # nosec B603
        return result.stdout
    except Exception:
        return ""


def kill_port(port):
    print(f"Checking port {port}...")
    # Specifically look for LISTENING state on the port
    output = run_cmd(["netstat", "-aon"])
    pids = set()
    for line in output.splitlines():
        if "LISTENING" in line and f":{port}" in line:
            parts = line.strip().split()
            if len(parts) > 4:
                pids.add(parts[-1])

    for pid in pids:
        print(f"Force-terminating PID {pid} (holding port {port})...")
        if str(pid).isdigit():
            subprocess.run(
                ["taskkill", "/F", "/PID", str(int(pid))],
                shell=False,
                capture_output=True,
            )  # nosec B603


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Stop theStudio stack and clear local port bindings. "
            "Volumes are PRESERVED unless --wipe-volumes is passed."
        )
    )
    parser.add_argument(
        "--wipe-volumes",
        action="store_true",
        help=(
            "Also delete every named volume: the production database, Redis, "
            "the object store, and the operator vault (stored provider API "
            "keys). Irreversible."
        ),
    )
    return parser.parse_args(argv)


def build_teardown_commands(*, wipe_volumes: bool) -> tuple[str, str]:
    """Return ``(make_target, fallback_cmd)``."""
    make_target = "make down-wipe" if wipe_volumes else "make down"
    volume_flag = " -v" if wipe_volumes else ""
    return (
        make_target,
        f"docker compose --env-file .env -f deploy/docker-compose.yaml down{volume_flag}",
    )


def main(argv: list[str] | None = None):
    args = parse_args(argv)

    print("==============================================")
    print("   theStudio Thorough Cleanup System")
    print("==============================================\n")

    # 1. Orchestrated Docker Shutdown
    print("[1/3] Tearing down Docker backend...")

    if args.wipe_volumes:
        print(
            "\n  *** --wipe-volumes: DELETING the production database, media\n"
            "  *** stores, and the operator vault (provider API keys). Irreversible.\n"
        )
    else:
        print("Volumes will be PRESERVED (pass --wipe-volumes to delete them).")

    make_target, fallback_cmd = build_teardown_commands(wipe_volumes=args.wipe_volumes)

    import shutil

    # Try matching 'make' target first if make is installed, otherwise fallback to direct docker compose.
    if shutil.which("make"):
        try:
            res = subprocess.run(shlex.split(make_target), check=False)  # nosec B602 B603
            if res.returncode != 0:
                print("Fallback: Using direct docker compose down...")
                subprocess.run(shlex.split(fallback_cmd), check=False)  # nosec B602 B603
        except FileNotFoundError:
            print("Fallback: Using direct docker compose down...")
            subprocess.run(shlex.split(fallback_cmd), check=False)  # nosec B602 B603
    else:
        print("GNU Make not found on PATH — using direct docker compose down...")
        subprocess.run(shlex.split(fallback_cmd), check=False)  # nosec B602 B603

    # 2. Aggressive Port Cleanup
    print("\n[2/3] Cleaning up lingering local processes and port bindings...")
    # Essential ports: 3000 (Local UI), 3200 (Docker UI), 8200-8202 (APIs), 8280 (Dashboard)
    target_ports = [3000, 3200, 8200, 8201, 8202, 8280]
    for port in target_ports:
        kill_port(port)

    # 3. Final Verification and Sweep
    print("\n[3/3] Final Verification...")
    time.sleep(1)  # Give OS a moment to release sockets
    failed_ports = []
    for port in target_ports:
        output = run_cmd(["netstat", "-aon"])
        is_active = False
        for line in output.splitlines():
            if "LISTENING" in line and f":{port}" in line:
                is_active = True
                break

        if is_active:
            print(f"  [X] Port {port} is STILL ACTIVE")
            failed_ports.append(port)
        else:
            print(f"  [OK] Port {port} is clear")

    if failed_ports:
        print(f"\nCleanup finished with warnings. Ports {failed_ports} could not be cleared.")
        print("You may need to close the related command windows manually.")
        sys.exit(1)
    else:
        print("\nSUCCESS: theStudio stack is stopped and local ports are clear.")
        if args.wipe_volumes:
            print("All named volumes were DELETED — the next start begins from empty stores.")
        else:
            print("Volumes preserved: productions, media and the vault are intact.")
        print("You can now safely run start_app.bat.")


if __name__ == "__main__":
    main()
