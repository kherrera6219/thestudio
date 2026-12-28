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

One render runs at a time and a few wait (``work.py``); probes, keyframes and sample clips
do not. A request whose caller went away, and a job that is deleted, end their FFmpeg at once.

Long films use staged jobs instead (build-out gap fix): the orchestrator opens a
job, uploads each input on its own, renders, then downloads the master as a
file, so neither side holds the whole film in one request or in memory.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import logging
import os
import re
import resource
import secrets
import shutil
import subprocess  # nosec B404 - only its types; work.py runs the tools
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from shared_runtime import config, environments, known_secrets
from shared_runtime.body_limit import BodyLimitMiddleware, max_request_bytes
from shared_runtime.logging_config import audit_log, configure_logging
from shared_runtime.reference import ReferenceMiddleware
from shared_runtime.version import VERSION, build_info

from . import c2pa_sign, color, measure, sample_clip, timeline, work

configure_logging("render-worker")
LOGGER = logging.getLogger(__name__)

config.check_at_start("render-worker")
config.refuse(
    [
        *([] if config.text("RENDER_WORKER_API_KEY") else ["RENDER_WORKER_API_KEY is not set"]),
        *(
            ["RENDER_SAMPLE_CLIPS makes test patterns, for sample mode only"]
            if config.flag("RENDER_SAMPLE_CLIPS")
            else []
        ),
    ]
)
known_secrets.refuse_known(
    environments.current(), {"RENDER_WORKER_API_KEY": config.text("RENDER_WORKER_API_KEY")}
)

app = FastAPI(title="theStudio render worker", version=VERSION)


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


# Media comes in base64 (a third larger) in two requests, and as plain files in the third.
# Each still counts the media itself against its own limit.
_MEDIA_JSON_BYTES = limits()["max_input_bytes"] * 4 // 3 + max_request_bytes()
app.add_middleware(
    BodyLimitMiddleware,
    larger=(
        (r"/render|/keyframes", _MEDIA_JSON_BYTES),
        (r"/jobs/[^/]+/inputs/[^/]+", limits()["max_input_bytes"]),
    ),
)

app.add_middleware(ReferenceMiddleware)

RENDERS = work.Queue()
# What each staged job is doing, so that deleting the job can end it.
_job_work: dict[str, work.Work] = {}
# How often a running request looks whether its caller is still there.
_LOOK_S = 0.25
_END_S = 5.0


class KeyframeRequest(BaseModel):
    name: str
    data: str = Field(description="base64 bytes of one clip")
    count: int = Field(default=3, ge=1, le=measure.MAX_KEYFRAMES)
    max_width: int = Field(default=512, ge=64, le=1920)
    audio: bool = Field(default=False, description="also return the sound as a small MP3")


class RenderRequest(BaseModel):
    spec: dict[str, Any]
    inputs: dict[str, str] = Field(default_factory=dict, description="name -> base64 bytes")


class SampleClipRequest(BaseModel):
    seed: str = Field(pattern="^[0-9a-f]{64}$", description="decides the clip's color and tone")
    duration_s: float = Field(ge=sample_clip.MIN_S, le=sample_clip.MAX_S)
    aspect_ratio: str = Field(default="16:9", max_length=8)


def _check_key(x_api_key: str | None) -> None:
    expected = config.text("RENDER_WORKER_API_KEY")
    if expected and not hmac.compare_digest(expected, (x_api_key or "").strip()):
        raise HTTPException(status_code=401, detail="render worker key required")


@app.exception_handler(subprocess.TimeoutExpired)
def _tool_timed_out(_request: Request, exc: subprocess.TimeoutExpired) -> JSONResponse:
    """FFmpeg or ffprobe ran out of time while reading or measuring a file."""
    argv = exc.cmd if isinstance(exc.cmd, list) else [str(exc.cmd)]
    LOGGER.warning("%s timed out after %.0f s", Path(argv[0]).name, exc.timeout)
    return JSONResponse(
        status_code=504,
        content={"detail": f"reading the media timed out after {exc.timeout:.0f} seconds"},
    )


@app.exception_handler(work.QueueFull)
def _busy(_request: Request, _exc: work.QueueFull) -> JSONResponse:
    """Another render has the machine; the caller asks again."""
    return JSONResponse(
        status_code=503,
        content={"detail": "another render is running; try again in a moment"},
        headers={"Retry-After": "5"},
    )


@app.exception_handler(work.Cancelled)
def _cancelled(_request: Request, _exc: work.Cancelled) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": "the render was cancelled"})


def _limit_child(cpu_s: int, file_bytes: int):  # pragma: no cover - runs in the child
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
    signer = c2pa_sign.config()
    return {
        "status": "ready",
        **build_info(),
        **limits(),
        "c2pa_signing": signer["enabled"],
        "c2pa_reason": signer["reason"],
    }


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


def _match_colors(
    spec: timeline.RenderSpec, inputs_dir: Path, folder: str, ffmpeg: str
) -> tuple[timeline.RenderSpec, int]:
    """Even out color between clips of one look group. Returns the spec and clips changed.

    A clip that cannot be measured is left as it is: matching never stops a render.
    """
    groups = ["" if clip.still else clip.look_group for clip in spec.clips]
    stats: dict[int, tuple[float, float, float]] = {}
    for index, clip in enumerate(spec.clips):
        if not groups[index] or groups.count(groups[index]) < 2:
            continue
        argv = color.stats_command(
            str(inputs_dir / clip.name),
            in_s=clip.in_s,
            duration_s=clip.duration_s,
            ffmpeg=ffmpeg,
        )
        try:
            done = run_tool(argv, timeout_s=120, max_file_bytes=10_000_000, cwd=folder)
        except subprocess.TimeoutExpired:
            continue
        measured = color.parse_stats(done.stdout) if done.returncode == 0 else None
        if measured:
            stats[index] = measured
    shifts = color.plan_shifts(groups, stats)
    clips = tuple(
        replace(clip, shift=shifts.get(index, clip.shift)) for index, clip in enumerate(spec.clips)
    )
    return replace(spec, clips=clips), len(shifts)


def _measure_mix(
    spec: timeline.RenderSpec, inputs_dir: Path, folder: str, ffmpeg: str
) -> timeline.Loudness | None:
    """How loud the mix is before the render. None (no sound, or no reading) means that
    the render sets the loudness as it goes, in one pass."""
    if timeline.is_silent(spec):
        return None
    cfg = limits()
    argv = timeline.loudness_pass_command(
        spec, inputs_dir=str(inputs_dir), ffmpeg=ffmpeg, threads=cfg["threads"]
    )
    done = run_tool(argv, timeout_s=cfg["timeout_s"], max_file_bytes=10_000_000, cwd=folder)
    found = measure.parse_loudnorm(done.stderr) if done.returncode == 0 else None
    return timeline.Loudness(**found) if found else None


def _render_in(
    folder: str,
    inputs_dir: Path,
    names: list[str],
    raw_spec: dict[str, Any],
    *,
    max_output_bytes: int,
) -> tuple[dict[str, Any], Path]:
    """Probe the staged inputs, run FFmpeg and measure the master. Returns (summary, master path)."""
    found = tools()
    cfg = limits()
    missing = sorted(_referenced(raw_spec) - set(names))
    if missing:
        raise HTTPException(status_code=422, detail=f"missing inputs: {', '.join(missing)}")
    started = time.monotonic()
    probes: dict[str, dict[str, Any]] = {}
    for name in names:
        out = run_tool(
            measure.probe_command(str(inputs_dir / name), ffprobe=str(found["ffprobe"])),
            timeout_s=60,
            max_file_bytes=10_000_000,
            cwd=folder,
        )
        probes[name] = measure.parse_probe(out.stdout)
        if not probes[name]["has_video"] and not probes[name]["has_audio"]:
            raise HTTPException(status_code=422, detail=f"input {name} is not a media file")
    try:
        spec = timeline.parse_spec(raw_spec, probes)
    except timeline.SpecError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for clip in spec.clips:
        if not probes[clip.name]["has_video"]:
            raise HTTPException(status_code=422, detail=f"clip {clip.name} has no picture")
    spec, color_matched = _match_colors(spec, inputs_dir, folder, str(found["ffmpeg"]))
    captions_srt = timeline.srt(spec.captions)
    captions_path = str(Path(folder) / "captions.srt")
    Path(captions_path).write_text(captions_srt, encoding="utf-8")
    chapters_path = None
    if spec.chapters:
        chapters_path = str(Path(folder) / "chapters.txt")
        Path(chapters_path).write_text(
            timeline.ffmetadata(spec.chapters, spec.duration_s), encoding="utf-8"
        )
    output = Path(folder) / "master.mp4"
    output.unlink(missing_ok=True)
    argv = timeline.build_command(
        spec,
        inputs_dir=str(inputs_dir),
        output_path=str(output),
        captions_path=captions_path,
        chapters_path=chapters_path,
        ffmpeg=str(found["ffmpeg"]),
        max_output_bytes=max_output_bytes,
        threads=cfg["threads"],
        loudness=_measure_mix(spec, inputs_dir, folder, str(found["ffmpeg"])),
    )
    try:
        done = run_tool(
            argv, timeout_s=cfg["timeout_s"], max_file_bytes=max_output_bytes, cwd=folder
        )
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="render timed out") from exc
    if done.returncode != 0 or not output.exists():
        raise HTTPException(status_code=500, detail=f"ffmpeg failed: {done.stderr[-800:]}")
    tags = raw_spec.get("metadata")
    title = str(tags.get("title") or "") if isinstance(tags, dict) else ""
    raw_c2pa = raw_spec.get("c2pa")
    signing = (
        c2pa_sign.sign_file(output, raw_c2pa, title)
        if isinstance(raw_c2pa, dict)
        else {"signed": False, "reason": "no c2pa block in the spec"}
    )
    probe = measure.parse_probe(
        run_tool(
            measure.probe_command(str(output), ffprobe=str(found["ffprobe"])),
            timeout_s=60,
            max_file_bytes=10_000_000,
            cwd=folder,
        ).stdout
    )
    loud = measure.parse_loudness(
        run_tool(
            measure.loudness_command(str(output), ffmpeg=str(found["ffmpeg"])),
            timeout_s=cfg["timeout_s"],
            max_file_bytes=10_000_000,
            cwd=folder,
        ).stderr
    )
    return {
        "mime_type": "video/mp4",
        "bytes": output.stat().st_size,
        "captions_srt": captions_srt,
        "captions_burned": bool(spec.burn_captions and spec.captions),
        "chapters": len(spec.chapters),
        "measurements": {**probe, **loud},
        "planned_duration_s": spec.duration_s,
        "render_seconds": round(time.monotonic() - started, 2),
        "c2pa": signing,
        "color_matched": color_matched,
    }, output


def _require_tools() -> None:
    if not all(tools().values()):
        raise HTTPException(status_code=503, detail="ffmpeg or ffprobe missing")


async def _working[T](
    request: Request, job: work.Work, do: Callable[[], T], *, turn: bool = False
) -> T:
    """Do FFmpeg work in a thread. It ends at once when the caller goes away.

    ``turn``: wait until no other render runs; ``work.QueueFull`` when too many wait.
    """
    cfg = limits()

    def in_thread() -> T:
        if not turn:
            with job.running():
                return do()
        with RENDERS.turn(job, cfg["queue"]), job.running(cfg["timeout_s"]):
            audit_log("render_started")
            done = do()
            audit_log("render_finished")
            return done

    doing = asyncio.create_task(run_in_threadpool(in_thread))
    try:
        while not (await asyncio.wait({doing}, timeout=_LOOK_S))[0]:
            if await request.is_disconnected():
                job.cancel()
    except asyncio.CancelledError:
        job.cancel()
        await asyncio.wait({doing})
        raise
    return doing.result()


@app.post("/render")
async def render(
    request: Request, payload: RenderRequest, x_api_key: str | None = Header(default=None)
) -> dict[str, Any]:
    """Render one master from ``payload.spec`` and the posted inputs (short productions)."""
    _check_key(x_api_key)
    _require_tools()
    return await _working(request, work.Work(), lambda: _render_posted(payload), turn=True)


def _render_posted(payload: RenderRequest) -> dict[str, Any]:
    cfg = limits()
    files = _decode_inputs(payload.inputs, cfg["max_input_bytes"])
    with tempfile.TemporaryDirectory(prefix="render-") as folder:
        inputs_dir = Path(folder) / "in"
        inputs_dir.mkdir()
        for name, body in files.items():
            (inputs_dir / name).write_bytes(body)
        summary, output = _render_in(
            folder, inputs_dir, list(files), payload.spec, max_output_bytes=cfg["max_output_bytes"]
        )
        body = output.read_bytes()
    return {"master_b64": base64.b64encode(body).decode("ascii"), **summary}


# ---------------------------------------------------------------------------
# Staged jobs (long films): inputs are uploaded one file at a time to a job
# directory on disk, and the master is downloaded as a file, so no request or
# response has to hold the whole film.
# ---------------------------------------------------------------------------

_JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_CHUNK = 1024 * 1024


class JobRenderRequest(BaseModel):
    spec: dict[str, Any]


def job_limits() -> dict[str, int]:
    """Staged-job limits (env overridable)."""
    return {
        "max_file_bytes": config.integer("RENDER_MAX_INPUT_BYTES"),
        "max_job_bytes": config.integer("RENDER_MAX_JOB_BYTES"),
        "max_job_output_bytes": config.integer("RENDER_MAX_JOB_OUTPUT_BYTES"),
        "ttl_s": config.integer("RENDER_JOB_TTL_SECONDS"),
    }


def jobs_root() -> Path:
    root = Path(config.text("RENDER_JOBS_DIR") or (Path(tempfile.gettempdir()) / "render-jobs"))
    root.mkdir(parents=True, exist_ok=True)
    return root


def _job_dir(job_id: str) -> Path:
    if not _JOB_ID_RE.match(job_id or ""):
        raise HTTPException(status_code=404, detail="job not found")
    path = jobs_root() / job_id
    if not path.is_dir():
        raise HTTPException(status_code=404, detail="job not found")
    return path


def _sweep_jobs(now: float | None = None) -> int:
    """Remove jobs older than the TTL (a client that died mid-job). Returns how many."""
    now = time.time() if now is None else now
    ttl = job_limits()["ttl_s"]
    removed = 0
    for path in jobs_root().iterdir():
        if path.is_dir() and _JOB_ID_RE.match(path.name) and now - path.stat().st_mtime > ttl:
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
    return removed


def _staged_bytes(job: Path) -> int:
    return sum(p.stat().st_size for p in (job / "in").iterdir() if p.is_file())


@app.post("/jobs", status_code=201)
def create_job(x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    """Open a staged render job."""
    _check_key(x_api_key)
    _sweep_jobs()
    job_id = secrets.token_hex(16)
    (jobs_root() / job_id / "in").mkdir(parents=True)
    # The caller waits this long for the render's answer: its turn, and the render itself.
    answer_s = int(work.TURN_S) + limits()["timeout_s"] + 60
    return {"job_id": job_id, **job_limits(), "render_answer_s": answer_s}


@app.put("/jobs/{job_id}/inputs/{name}")
async def upload_input(
    job_id: str, name: str, request: Request, x_api_key: str | None = Header(default=None)
) -> dict[str, Any]:
    """Stream one input file into the job, within the per-file and per-job limits."""
    _check_key(x_api_key)
    job = _job_dir(job_id)
    try:
        safe = timeline.safe_name(name)
    except timeline.SpecError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    cfg = job_limits()
    target = job / "in" / safe
    target.unlink(missing_ok=True)
    room = cfg["max_job_bytes"] - _staged_bytes(job)
    written = 0
    partial = target.with_suffix(target.suffix + ".part")
    try:
        with partial.open("wb") as out:
            async for chunk in request.stream():
                written += len(chunk)
                if written > cfg["max_file_bytes"] or written > room:
                    raise HTTPException(
                        status_code=413, detail=f"input {safe} exceeds the size limit"
                    )
                out.write(chunk)
        if written == 0:
            raise HTTPException(status_code=422, detail=f"input {safe} is empty")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return {"name": safe, "bytes": written}


@app.post("/jobs/{job_id}/render")
async def render_job(
    request: Request,
    job_id: str,
    payload: JobRenderRequest,
    x_api_key: str | None = Header(default=None),
) -> dict[str, Any]:
    """Render the job's master from its staged inputs; fetch it from ``/jobs/{id}/master``.

    503 with ``Retry-After`` when another render does not end in time or too many wait. A
    caller that goes away ends the render and removes the job.
    """
    _check_key(x_api_key)
    folder = _job_dir(job_id)
    _require_tools()
    if job_id in _job_work:
        raise HTTPException(status_code=409, detail="this job is already being rendered")
    job = _job_work[job_id] = work.Work()
    try:
        return await _working(request, job, lambda: _render_staged(folder, payload.spec), turn=True)
    finally:
        _job_work.pop(job_id, None)
        if job.cancelled:
            shutil.rmtree(folder, ignore_errors=True)


def _render_staged(folder: Path, spec: dict[str, Any]) -> dict[str, Any]:
    names = sorted(p.name for p in (folder / "in").iterdir() if p.is_file())
    summary, output = _render_in(
        str(folder),
        folder / "in",
        names,
        spec,
        max_output_bytes=job_limits()["max_job_output_bytes"],
    )
    digest = hashlib.sha256()
    with output.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(chunk)
    return {**summary, "job_id": folder.name, "sha256": digest.hexdigest()}


@app.get("/jobs/{job_id}/master")
def download_master(job_id: str, x_api_key: str | None = Header(default=None)) -> FileResponse:
    """The rendered master, streamed."""
    _check_key(x_api_key)
    output = _job_dir(job_id) / "master.mp4"
    if not output.is_file():
        raise HTTPException(status_code=404, detail="the job has no master yet")
    return FileResponse(output, media_type="video/mp4", filename="master.mp4")


@app.delete("/jobs/{job_id}")
def delete_job(job_id: str, x_api_key: str | None = Header(default=None)) -> dict[str, Any]:
    """End the job's render, if it runs or waits, and remove the job's files."""
    _check_key(x_api_key)
    folder = _job_dir(job_id)
    if (job := _job_work.get(job_id)) is not None:
        job.cancel()
        # The tools are killed; this is for the thread that read their output.
        job.ended.wait(_END_S)
    shutil.rmtree(folder, ignore_errors=True)
    return {"job_id": job_id, "deleted": True}


@app.post("/keyframes")
async def keyframes(
    request: Request, payload: KeyframeRequest, x_api_key: str | None = Header(default=None)
) -> dict[str, Any]:
    """Sample JPEG keyframes from one clip and measure its sound, for Creative QC."""
    _check_key(x_api_key)
    _require_tools()
    return await _working(request, work.Work(), lambda: _keyframes(payload))


def _keyframes(payload: KeyframeRequest) -> dict[str, Any]:
    found = tools()
    cfg = limits()
    files = _decode_inputs({payload.name: payload.data}, cfg["max_input_bytes"])
    name, body = next(iter(files.items()))
    with tempfile.TemporaryDirectory(prefix="frames-") as folder:
        clip = Path(folder) / name
        clip.write_bytes(body)
        probe = measure.parse_probe(
            run_tool(
                measure.probe_command(str(clip), ffprobe=str(found["ffprobe"])),
                timeout_s=60,
                max_file_bytes=10_000_000,
                cwd=folder,
            ).stdout
        )
        if not probe["has_video"]:
            raise HTTPException(status_code=422, detail=f"input {name} has no picture")
        frames = []
        for index, at in enumerate(measure.keyframe_times(probe["duration_s"], payload.count)):
            out = Path(folder) / f"frame{index}.jpg"
            run_tool(
                measure.frame_command(
                    str(clip),
                    at,
                    str(out),
                    max_width=payload.max_width,
                    ffmpeg=str(found["ffmpeg"]),
                ),
                timeout_s=120,
                max_file_bytes=20_000_000,
                cwd=folder,
            )
            if out.exists():
                frames.append(
                    {
                        "at_s": at,
                        "mime_type": "image/jpeg",
                        "b64": base64.b64encode(out.read_bytes()).decode("ascii"),
                    }
                )
        loud: dict[str, float | None] = {"integrated_lufs": None, "true_peak_db": None}
        if probe["has_audio"]:
            loud = measure.parse_loudness(
                run_tool(
                    measure.loudness_command(str(clip), ffmpeg=str(found["ffmpeg"])),
                    timeout_s=300,
                    max_file_bytes=10_000_000,
                    cwd=folder,
                ).stderr
            )
        audio_b64 = ""
        if payload.audio and probe["has_audio"]:
            sound = Path(folder) / "sound.mp3"
            run_tool(
                measure.audio_command(str(clip), str(sound), ffmpeg=str(found["ffmpeg"])),
                timeout_s=300,
                max_file_bytes=20_000_000,
                cwd=folder,
            )
            if sound.exists():
                audio_b64 = base64.b64encode(sound.read_bytes()).decode("ascii")
    if not frames:
        raise HTTPException(status_code=422, detail=f"no frames could be read from {name}")
    return {
        "frames": frames,
        "measurements": {**probe, **loud},
        **({"audio_b64": audio_b64, "audio_mime_type": "audio/mpeg"} if audio_b64 else {}),
    }


def sample_clips_on() -> bool:
    return config.flag("RENDER_SAMPLE_CLIPS")


@app.post("/sample-clip")
async def make_sample_clip(
    request: Request, payload: SampleClipRequest, x_api_key: str | None = Header(default=None)
) -> dict[str, Any]:
    """One labelled test-pattern clip with a tone, for the studio's free sample mode."""
    _check_key(x_api_key)
    if not sample_clips_on():
        raise HTTPException(
            status_code=404,
            detail="sample clips are off; set RENDER_SAMPLE_CLIPS=1 on the render worker",
        )
    _require_tools()
    return await _working(request, work.Work(), lambda: _sample_clip(payload))


def _sample_clip(payload: SampleClipRequest) -> dict[str, Any]:
    cfg = limits()
    try:
        width, height = sample_clip.size_for(payload.aspect_ratio)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    with tempfile.TemporaryDirectory(prefix="sample-") as folder:
        label = timeline.Caption(0.0, sample_clip.MAX_S + 1, sample_clip.LABEL)
        (Path(folder) / "label.srt").write_text(timeline.srt((label,)), encoding="utf-8")
        output = Path(folder) / "clip.mp4"
        done = run_tool(
            sample_clip.command(
                seed=payload.seed,
                duration_s=payload.duration_s,
                aspect_ratio=payload.aspect_ratio,
                label_name="label.srt",
                out=str(output),
                ffmpeg=str(tools()["ffmpeg"]),
            ),
            timeout_s=min(cfg["timeout_s"], 120),
            max_file_bytes=min(cfg["max_output_bytes"], sample_clip.MAX_BYTES),
            cwd=folder,
        )
        if done.returncode != 0 or not output.exists():
            raise HTTPException(status_code=500, detail=f"ffmpeg failed: {done.stderr[-800:]}")
        body = output.read_bytes()
    return {
        "clip_b64": base64.b64encode(body).decode("ascii"),
        "mime_type": "video/mp4",
        "duration_s": payload.duration_s,
        "width": width,
        "height": height,
    }
