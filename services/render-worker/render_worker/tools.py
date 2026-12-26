"""tools.py: FFmpeg and ffprobe, run within limits."""

from __future__ import annotations

import os
import resource
import shutil
import subprocess  # nosec B404 - only its types; work.py runs the tools
from collections.abc import Callable

from shared_runtime import config

from . import work


def limits() -> dict[str, int]:
    """Configured limits (env overridable)."""
    return {
        "max_input_bytes": config.integer("RENDER_MAX_INPUT_BYTES"),
        "max_output_bytes": config.integer("RENDER_MAX_OUTPUT_BYTES"),
        "timeout_s": config.integer("RENDER_TIMEOUT_SECONDS"),
        "threads": config.integer("RENDER_THREADS"),
        # Renders that may wait while one runs.
        "queue": config.integer("RENDER_QUEUE"),
    }


def _limit_child(
    cpu_s: int, file_bytes: int
) -> Callable[[], None]:  # pragma: no cover - runs in the child
    def apply() -> None:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return apply


def run_tool(
    argv: list[str], *, timeout_s: int, max_file_bytes: int, cwd: str
) -> subprocess.CompletedProcess[str]:
    """Run FFmpeg or ffprobe with no shell, a clean environment and resource limits.

    It gets a process group of its own, and the group dies with the work it is part of.
    """
    return work.run(
        argv,
        timeout_s=timeout_s,
        cwd=cwd,
        env={"PATH": os.getenv("PATH", "/usr/bin:/bin"), "HOME": cwd},
        preexec_fn=_limit_child(timeout_s * max(1, limits()["threads"]), max_file_bytes),
    )


def installed() -> dict[str, str | None]:
    """Paths of the media tools, or None when missing."""
    return {"ffmpeg": shutil.which("ffmpeg"), "ffprobe": shutil.which("ffprobe")}


def job_limits() -> dict[str, int]:
    """Staged-job limits (env overridable)."""
    return {
        "max_file_bytes": config.integer("RENDER_MAX_INPUT_BYTES"),
        "max_job_bytes": config.integer("RENDER_MAX_JOB_BYTES"),
        "max_job_output_bytes": config.integer("RENDER_MAX_JOB_OUTPUT_BYTES"),
        "ttl_s": config.integer("RENDER_JOB_TTL_SECONDS"),
    }
