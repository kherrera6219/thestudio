"""work.py: running FFmpeg so that it can be ended, and one render at a time.

A piece of work (one request) runs its tools one after the other in a thread. Each tool has
a process group of its own; ``Work.cancel`` kills the group and lets no other tool start.
Two renders side by side would each take twice as long and could run out of memory, so
renders take turns.
"""

from __future__ import annotations

import os
import signal
import subprocess  # nosec B404
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final

# How long a render waits for its turn before the caller has to ask again.
TURN_S: Final[float] = 300.0


class Cancelled(Exception):
    """The work was cancelled, or its caller went away."""


class QueueFull(Exception):
    """Other renders are first, and there is no room to wait or no time left for it."""


class Work:
    """One request's tools."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: subprocess.Popen[str] | None = None
        self._until: float | None = None
        self._wake: Callable[[], None] | None = None
        self.cancelled = False
        # The thread is done with it, however it ended.
        self.ended = threading.Event()

    def cancel(self) -> None:
        """Kill the tool that runs and start no other. Safe to call twice."""
        with self._lock:
            self.cancelled = True
            if self._process is not None:
                _kill(self._process)
            wake = self._wake
        if wake is not None:
            wake()

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled

    @contextmanager
    def running(self, seconds: float | None = None) -> Iterator[None]:
        """Everything ``run`` starts inside belongs to this work, for ``seconds`` in all."""
        self._until = None if seconds is None else time.monotonic() + seconds
        token = _current.set(self)
        try:
            self.check()
            yield
        finally:
            _current.reset(token)
            self.ended.set()

    @contextmanager
    def waking(self, wake: Callable[[], None]) -> Iterator[None]:
        """Call ``wake`` when the work is cancelled inside."""
        with self._lock:
            self._wake = wake
        try:
            yield
        finally:
            with self._lock:
                self._wake = None

    def start(self, make: Callable[[], subprocess.Popen[str]]) -> subprocess.Popen[str]:
        with self._lock:  # never a tool that ``cancel`` did not see
            self.check()
            self._process = make()
            return self._process

    def left(self, timeout_s: float) -> float:
        """What a tool may take: its own limit, or what is left for the whole work."""
        if self._until is None:
            return timeout_s
        return max(0.0, min(timeout_s, self._until - time.monotonic()))


_current: ContextVar[Work | None] = ContextVar("render_work", default=None)


def _kill(process: subprocess.Popen[str]) -> None:
    """Kill a tool and everything it started. Its output is thrown away, so no goodbye."""
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:  # pragma: no cover - it ended just now
            return


def run(
    argv: list[str],
    *,
    timeout_s: float,
    cwd: str,
    env: dict[str, str],
    preexec_fn: Callable[[], None],
) -> subprocess.CompletedProcess[str]:
    """Like ``subprocess.run``, but a timeout or a cancelled work ends the whole group."""
    work = _current.get() or Work()

    def start() -> subprocess.Popen[str]:
        return subprocess.Popen(  # nosec B603
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            preexec_fn=preexec_fn,
            process_group=0,
        )

    limit = work.left(timeout_s)
    with work.start(start) as process:
        try:
            stdout, stderr = process.communicate(timeout=limit)
        except BaseException:
            _kill(process)
            raise
    work.check()
    return subprocess.CompletedProcess(argv, process.returncode, stdout, stderr)


class Queue:
    """Renders take turns, in the order they came."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._line: list[Work] = []

    @contextmanager
    def turn(self, work: Work, may_wait: int) -> Iterator[None]:
        """Wait until ``work`` is first in line, and keep the others out while it runs."""
        with self._changed:
            if len(self._line) > may_wait:
                work.ended.set()
                raise QueueFull
            self._line.append(work)
        try:
            with work.waking(self._wake), self._changed:
                first = self._changed.wait_for(
                    lambda: work.cancelled or self._line[0] is work, timeout=TURN_S
                )
            work.check()
            if not first:
                raise QueueFull
            yield
        finally:
            with self._changed:
                self._line.remove(work)
                self._changed.notify_all()
            work.ended.set()

    def _wake(self) -> None:
        with self._changed:
            self._changed.notify_all()
