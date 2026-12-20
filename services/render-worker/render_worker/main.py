"""render-worker: the studio's isolated FFmpeg service (build-out PR 7).

The orchestrator posts a render spec plus the input files (base64). The
worker writes them into a fresh temporary directory, probes them, runs one
FFmpeg command and returns the master, its captions and its measurements.

Isolation, in layers:
- the container has no route out (compose network ``internal: true``), runs as
  a non-root user on a read-only root file system with a size-capped /tmp;
- FFmpeg and ffprobe may only open local files (``-protocol_whitelist file``);
- input names are checked against a strict pattern and live in the job dir;
- every process has a wall-clock timeout, a CPU limit and a file-size limit,
  and FFmpeg's own ``-fs`` and ``-t`` cap the output;
- the request body and each input are size-limited.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import os
import resource
import shutil
import subprocess  # nosec B404
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import measure, timeline

app = FastAPI(title="theStudio render worker", version="1.0.0")


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, "") or default))
    except ValueError:
        return default


def limits() -> dict[str, int]:
    """Configured limits (env overridable)."""
    return {
        "max_input_bytes": _int_env("RENDER_MAX_INPUT_BYTES", 1_500_000_000),
        "max_output_bytes": _int_env("RENDER_MAX_OUTPUT_BYTES", 2_000_000_000),
        "timeout_s": _int_env("RENDER_TIMEOUT_SECONDS", 1800),
        "threads": _int_env("RENDER_THREADS", 2),
    }


class KeyframeRequest(BaseModel):
    name: str
    data: str = Field(description="base64 bytes of one clip")
    count: int = Field(default=3, ge=1, le=8)
    max_width: int = Field(default=512, ge=64, le=1920)


class RenderRequest(BaseModel):
    spec: dict[str, Any]
    inputs: dict[str, str] = Field(default_factory=dict, description="name -> base64 bytes")


def _check_key(x_api_key: str | None) -> None:
    expected = (os.getenv("RENDER_WORKER_API_KEY") or "").strip()
    if expected and not hmac.compare_digest(expected, (x_api_key or "").strip()):
        raise HTTPException(status_code=401, detail="render worker key required")


def _limit_child(cpu_s: int, file_bytes: int):  # pragma: no cover - runs in the child
    def apply() -> None:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return apply


def run_tool(argv: list[str], *, timeout_s: int, max_file_bytes: int, cwd: str) -> subprocess.CompletedProcess[str]:
    """Run FFmpeg or ffprobe with no shell, a clean environment and resource limits."""
    return subprocess.run(  # nosec B603
        argv,
        cwd=cwd,
        env={"PATH": os.getenv("PATH", "/usr/bin:/bin"), "HOME": cwd},
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
        preexec_fn=_limit_child(timeout_s * max(1, limits()["threads"]), max_file_bytes),  # noqa: PLW1509
    )


def tools() -> dict[str, str | None]:
    """Paths of the media tools, or None when missing."""
    return {"ffmpeg": shutil.which("ffmpeg"), "ffprobe": shutil.which("ffprobe")}


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz() -> dict[str, Any]:
    """Ready when FFmpeg and ffprobe are installed."""
    found = tools()
    if not all(found.values()):
        raise HTTPException(status_code=503, detail="ffmpeg or ffprobe missing")
    return {"status": "ready", **limits()}


def _decode_inputs(inputs: dict[str, str], max_bytes: int) -> dict[str, bytes]:
    decoded: dict[str, bytes] = {}
    total = 0
    for name, data in inputs.items():
        try:
            safe = timeline.safe_name(name)
        except timeline.SpecError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            body = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"input {safe} is not base64") from exc
        total += len(body)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail="inputs exceed the size limit")
        decoded[safe] = body
    return decoded


def _referenced(spec: dict[str, Any]) -> set[str]:
    names = {str(c.get("name")) for c in spec.get("clips") or [] if isinstance(c, dict)}
    names |= {str(v.get("name")) for v in spec.get("voice") or [] if isinstance(v, dict)}
    if isinstance(spec.get("music"), dict):
        names.add(str(spec["music"].get("name")))
    return names


@app.post("/render")
def render(payload: RenderRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    """Render one master from ``payload.spec`` and the posted inputs."""
    _check_key(x_api_key)
    found = tools()
    if not all(found.values()):
        raise HTTPException(status_code=503, detail="ffmpeg or ffprobe missing")
    cfg = limits()
    files = _decode_inputs(payload.inputs, cfg["max_input_bytes"])
    missing = sorted(_referenced(payload.spec) - set(files))
    if missing:
        raise HTTPException(status_code=422, detail=f"missing inputs: {', '.join(missing)}")
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="render-") as work:
        inputs_dir = Path(work) / "in"
        inputs_dir.mkdir()
        for name, body in files.items():
            (inputs_dir / name).write_bytes(body)
        probes: dict[str, dict[str, Any]] = {}
        for name in files:
            out = run_tool(
                measure.probe_command(str(inputs_dir / name), ffprobe=str(found["ffprobe"])),
                timeout_s=60, max_file_bytes=10_000_000, cwd=work,
            )
            probes[name] = measure.parse_probe(out.stdout)
            if not probes[name]["has_video"] and not probes[name]["has_audio"]:
                raise HTTPException(status_code=422, detail=f"input {name} is not a media file")
        try:
            spec = timeline.parse_spec(payload.spec, probes)
        except timeline.SpecError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        for clip in spec.clips:
            if not probes[clip.name]["has_video"]:
                raise HTTPException(status_code=422, detail=f"clip {clip.name} has no picture")
        captions_srt = timeline.srt(spec.captions)
        captions_path = str(Path(work) / "captions.srt")
        Path(captions_path).write_text(captions_srt, encoding="utf-8")
        chapters_path = None
        if spec.chapters:
            chapters_path = str(Path(work) / "chapters.txt")
            Path(chapters_path).write_text(
                timeline.ffmetadata(spec.chapters, spec.duration_s), encoding="utf-8"
            )
        output = str(Path(work) / "master.mp4")
        argv = timeline.build_command(
            spec, inputs_dir=str(inputs_dir), output_path=output, captions_path=captions_path,
            chapters_path=chapters_path,
            ffmpeg=str(found["ffmpeg"]), max_output_bytes=cfg["max_output_bytes"],
            threads=cfg["threads"],
        )
        try:
            done = run_tool(argv, timeout_s=cfg["timeout_s"], max_file_bytes=cfg["max_output_bytes"], cwd=work)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="render timed out") from exc
        if done.returncode != 0 or not Path(output).exists():
            raise HTTPException(status_code=500, detail=f"ffmpeg failed: {done.stderr[-800:]}")
        probe = measure.parse_probe(
            run_tool(measure.probe_command(output, ffprobe=str(found["ffprobe"])),
                     timeout_s=60, max_file_bytes=10_000_000, cwd=work).stdout
        )
        loud = measure.parse_loudness(
            run_tool(measure.loudness_command(output, ffmpeg=str(found["ffmpeg"])),
                     timeout_s=cfg["timeout_s"], max_file_bytes=10_000_000, cwd=work).stderr
        )
        body = Path(output).read_bytes()
    return {
        "master_b64": base64.b64encode(body).decode("ascii"),
        "mime_type": "video/mp4",
        "bytes": len(body),
        "captions_srt": captions_srt,
        "captions_burned": bool(spec.burn_captions and spec.captions),
        "chapters": len(spec.chapters),
        "measurements": {**probe, **loud},
        "planned_duration_s": spec.duration_s,
        "render_seconds": round(time.monotonic() - started, 2),
    }


@app.post("/keyframes")
def keyframes(payload: KeyframeRequest, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    """Sample JPEG keyframes from one clip and measure its sound, for Creative QC."""
    _check_key(x_api_key)
    found = tools()
    if not all(found.values()):
        raise HTTPException(status_code=503, detail="ffmpeg or ffprobe missing")
    cfg = limits()
    files = _decode_inputs({payload.name: payload.data}, cfg["max_input_bytes"])
    name, body = next(iter(files.items()))
    with tempfile.TemporaryDirectory(prefix="frames-") as work:
        clip = Path(work) / name
        clip.write_bytes(body)
        probe = measure.parse_probe(
            run_tool(measure.probe_command(str(clip), ffprobe=str(found["ffprobe"])),
                     timeout_s=60, max_file_bytes=10_000_000, cwd=work).stdout
        )
        if not probe["has_video"]:
            raise HTTPException(status_code=422, detail=f"input {name} has no picture")
        frames = []
        for index, at in enumerate(measure.keyframe_times(probe["duration_s"], payload.count)):
            out = Path(work) / f"frame{index}.jpg"
            run_tool(measure.frame_command(str(clip), at, str(out), max_width=payload.max_width,
                                           ffmpeg=str(found["ffmpeg"])),
                     timeout_s=120, max_file_bytes=20_000_000, cwd=work)
            if out.exists():
                frames.append({"at_s": at, "mime_type": "image/jpeg",
                               "b64": base64.b64encode(out.read_bytes()).decode("ascii")})
        loud: dict[str, float | None] = {"integrated_lufs": None, "true_peak_db": None}
        if probe["has_audio"]:
            loud = measure.parse_loudness(
                run_tool(measure.loudness_command(str(clip), ffmpeg=str(found["ffmpeg"])),
                         timeout_s=300, max_file_bytes=10_000_000, cwd=work).stderr
            )
    if not frames:
        raise HTTPException(status_code=422, detail=f"no frames could be read from {name}")
    return {"frames": frames, "measurements": {**probe, **loud}}
