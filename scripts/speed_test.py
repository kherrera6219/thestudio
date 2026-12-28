"""How fast the studio answers with 1,000 films, and whether that got worse.

    python scripts/speed_test.py --dsn "host=... user=postgres dbname=postgres"

It starts the real services on a new database (``speed_stack.py``), fills it, and lets people
use it the way the console does: ``--users`` of them open pages, wait a moment and change
something now and then. It does so four times: on a calm studio, during a shoot, with the render
worker gone and with Redis gone. Nothing here costs money.

The run fails when
- an answer is an error, or 95% of the reads or writes are not within the target;
- the usual (median) answer takes more than twice as long as in ``deploy/speed-baseline.json``;
- a page asks the database more often, or gets a much larger answer, than the baseline says.

The first two depend on the machine. A shared CI machine can be half as fast as the last one,
and slower for some seconds. So the baseline is stretched by how long a fixed piece of work takes
here (``pace``), only medians are compared with it, small differences never count, and a part
that misses is measured once more and fails only when it misses again. The third does not depend
on the machine at all, and catches a query in a loop long before anyone feels it.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
import os
import random
import sys
import tempfile
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))

from speed_stack import KEY, ROOT, Stack
from statement_counter import StatementCounter

BASELINE = ROOT / "deploy" / "speed-baseline.json"
READ_P95_MS = 250.0
WRITE_P95_MS = 500.0
# Slower than the baseline means: this many times, and by at least this much.
SLOWER = 2.0
SLOWER_MS = 25.0
BIGGER = 1.5
SCENARIOS = ("calm", "shoot", "no-render-worker", "no-redis")
_LIST = "/v1/productions?summary=true&limit=50"


@dataclass
class Sample:
    kind: str  # read | write
    route: str
    ms: float
    problem: str = ""


@dataclass
class Result:
    name: str
    users: int
    seconds: float
    samples: list[Sample] = field(default_factory=list)

    def numbers(self) -> dict[str, Any]:
        routes: dict[str, list[float]] = defaultdict(list)
        for sample in self.samples:
            routes[sample.route].append(sample.ms)
        problems = [f"{s.route}: {s.problem}" for s in self.samples if s.problem]
        return {
            "users": self.users,
            "seconds": round(self.seconds, 1),
            "requests": len(self.samples),
            "per_second": round(len(self.samples) / self.seconds, 1),
            "errors": len(problems),
            "problems": sorted(set(problems))[:10],
            **{kind: spread([s.ms for s in self.samples if s.kind == kind]) for kind in KINDS},
            "routes": {route: spread(found) for route, found in sorted(routes.items())},
        }


KINDS = ("read", "write")


def spread(values: list[float]) -> dict[str, float]:
    found = sorted(values) or [0.0]

    def at(share: float) -> float:
        return round(found[min(len(found), math.ceil(share * len(found))) - 1], 1)

    return {"count": len(values), "p50": at(0.5), "p95": at(0.95), "max": round(found[-1], 1)}


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------


class Person:
    """Opens the console's pages, with the requests that each of them really sends."""

    def __init__(self, api: httpx.AsyncClient, films: list[str], result: Result, seed: int) -> None:
        self.api = api
        self.films = films
        self.result = result
        self.chance = random.Random(seed)  # nosec B311 - which page comes next
        self.made = 0

    async def _ask(self, method: str, path: str, route: str = "", body: Any = None) -> Any:
        kind = "read" if method == "GET" else "write"
        route = route or path.split("?")[0]
        started = time.perf_counter()
        problem, found = "", None
        try:
            answer = await self.api.request(method, path, json=body)
            # Not ready is the right answer while something is missing, not a failure.
            if answer.status_code >= 400 and not (path == "/readyz" and answer.status_code == 503):
                problem = f"HTTP {answer.status_code}"
            elif method != "GET":
                found = answer.json()
        except httpx.HTTPError as exc:
            problem = type(exc).__name__
        ms = (time.perf_counter() - started) * 1000
        self.result.samples.append(Sample(kind, f"{method} {route}", ms, problem))
        return found

    async def _look(self, *paths: str, film: str = "") -> None:
        """A page sends its requests at the same time."""
        await asyncio.gather(
            *(self._ask("GET", path, path.replace(film, "{id}").split("?")[0]) for path in paths)
            if film
            else (self._ask("GET", path) for path in paths)
        )

    async def home(self) -> None:
        await self._look(f"{_LIST}&status=in_review", "/v1/studio/spend", "/health", "/readyz")

    async def bell(self) -> None:
        await self._look("/v1/operations/alerts?limit=20")

    async def library(self) -> None:
        await self._look(_LIST, "/v1/studio/spend")
        if self.chance.random() < 0.3:
            await self._look(f"{_LIST}&q=harbor")

    async def film(self) -> None:
        pid = self.chance.choice(self.films)
        at = f"/v1/productions/{pid}"
        await self._look(
            at, f"{at}/assets?limit=200", f"{at}/assets?limit=1000&kind=video",
            f"{at}/status-sheet", film=pid,
        )  # fmt: skip
        for _ in range(2):
            await asyncio.sleep(self.chance.uniform(0.5, 1.5))
            await self._look(at, film=pid)

    async def screening(self) -> None:
        pid = self.chance.choice(self.films)
        await self._look(f"/v1/productions/{pid}", f"/v1/productions/{pid}/masters", film=pid)

    async def health(self) -> None:
        await self._look("/v1/operations/health", "/v1/maintenance/upkeep")

    async def crew(self) -> None:
        await self._look("/v1/operations/agents", "/v1/operations/events?limit=50")

    async def databases(self) -> None:
        await self._look("/v1/operations/summary")

    async def write(self) -> None:
        self.made += 1
        title = {"title": f"Speed test {self.chance.randrange(10**9)}"}
        made = await self._ask("POST", "/v1/productions", body=title)
        if made is None:
            return
        at = f"/v1/productions/{made['production_id']}"
        await asyncio.sleep(self.chance.uniform(0.2, 0.8))
        await self._ask("DELETE", at, "/v1/productions/{id}")
        await self._ask("POST", f"{at}/restore", "/v1/productions/{id}/restore")
        await self._ask("DELETE", at, "/v1/productions/{id}")

    async def use(self, until: float) -> None:
        pages: tuple[tuple[Callable[[], Awaitable[None]], int], ...] = (
            (self.home, 5), (self.bell, 2), (self.library, 4), (self.film, 6), (self.screening, 2),
            (self.health, 2), (self.crew, 1), (self.databases, 1), (self.write, 4),
        )  # fmt: skip
        await asyncio.sleep(self.chance.uniform(0, 1.5))
        while time.perf_counter() < until:
            page = self.chance.choices([p for p, _ in pages], [w for _, w in pages])[0]
            await page()
            await asyncio.sleep(self.chance.uniform(0.5, 1.5))


async def let_people_in(stack: Stack, name: str, films: list[str], users: int, s: float) -> Result:
    started = time.perf_counter()
    result = Result(name, users, s)
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=None)
    async with httpx.AsyncClient(
        base_url=stack.gateway, headers={"x-api-key": KEY}, timeout=30, limits=limits
    ) as api:
        await asyncio.gather(
            *(Person(api, films, result, seed).use(started + s) for seed in range(users))
        )
    result.seconds = time.perf_counter() - started
    return result


# ---------------------------------------------------------------------------
# What does not depend on the machine
# ---------------------------------------------------------------------------


def count_work(stack: Stack, film: str) -> dict[str, dict[str, int]]:
    """Statements and bytes for each page's requests, one at a time.

    Asked of an orchestrator of its own, without the gateway. What its background work asks
    meanwhile is left out by taking the least of five tries.
    """
    counter = StatementCounter(stack.dsn)
    stack.start_counted(counter.dsn)
    asked = {
        "productions": "productions?summary=true&limit=50",
        "productions, searched": "productions?summary=true&limit=50&q=harbor",
        "one film": f"productions/{film}",
        "its files": f"productions/{film}/assets?limit=200",
        "its takes": f"productions/{film}/assets?limit=1000&kind=video",
        "its status sheet": f"productions/{film}/status-sheet",
        "its masters": f"productions/{film}/masters",
        "spending": "studio/spend",
        "alerts": "operations/alerts?limit=20",
        "health": "operations/health",
        "agents": "operations/agents",
        "events": "operations/events?limit=50",
        "summary": "operations/summary",
    }
    found = {}
    try:
        for name, path in asked.items():
            tries = []
            for _ in range(5):
                before = counter.count
                answer = stack.api.get(f"{stack.counted}/internal/{path}")
                answer.raise_for_status()
                tries.append((counter.count - before, len(answer.content)))
            found[name] = {"statements": min(tries)[0], "bytes": min(size for _, size in tries)}
    finally:
        stack.kill("counted")
        counter.close()
    return found


def pace() -> float:
    """Milliseconds for a fixed piece of work of the kind the services do: the best of a few."""
    text = json.dumps([{"id": n, "title": f"film {n}", "cost": n / 7} for n in range(2000)])
    tries = []
    for _ in range(15):
        started = time.perf_counter()
        for _ in range(4):
            json.dumps(sorted(json.loads(text), key=lambda one: one["title"]))
        tries.append((time.perf_counter() - started) * 1000)
    return round(min(tries), 2)


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------


def misses(found: dict[str, Any], base: dict[str, Any] | None, slower_here: float) -> list[str]:
    """What is wrong with one part. ``base`` is the same part of the baseline, if it is there."""
    wrong = []
    if found["errors"]:
        wrong.append(f"{found['errors']} errors: {'; '.join(found['problems'])}")
    for kind, target in (("read", READ_P95_MS), ("write", WRITE_P95_MS)):
        # The targets are for 20 people; more of them may wait in proportion.
        allowed = target * max(1.0, found["users"] / 20)
        if found[kind]["p95"] > allowed:
            wrong.append(f"95% of the {kind}s took up to {found[kind]['p95']} ms, not {allowed:g}")
        if base is None or base["users"] != found["users"]:
            continue
        usual = base[kind]["p50"] * slower_here
        if found[kind]["p50"] > max(usual * SLOWER, usual + SLOWER_MS):
            wrong.append(f"the usual {kind} took {found[kind]['p50']} ms; it was {usual:.1f} ms")
    return wrong


def more_work(found: dict[str, Any], base: dict[str, Any]) -> list[str]:
    wrong = []
    for name, now in found.items():
        was = base.get(name)
        if was is None:
            continue
        if now["statements"] > was["statements"]:
            wrong.append(
                f"{name}: {now['statements']} database statements, it was {was['statements']}"
            )
        if now["bytes"] > was["bytes"] * BIGGER + 1000:
            wrong.append(f"{name}: an answer of {now['bytes']} bytes, it was {was['bytes']}")
    return wrong


def as_markdown(report: dict[str, Any]) -> str:
    made = report["library"]
    lines = [
        f"## Speed test: {'passed' if not report['wrong'] else 'FAILED'}",
        "",
        f"{made['productions']:,} productions, {made['production_shots']:,} shots, "
        f"{made['production_assets']:,} files. This machine takes {report['slower_here']:.2f} "
        "times as long as the one of the baseline.",
        "",
        "| Part | People | Requests | Errors | Reads p50 / p95 | Writes p50 / p95 |",
        "|---|---|---|---|---|---|",
    ]
    for name, one in report["parts"].items():
        read, write = one["read"], one["write"]
        lines.append(
            f"| {name} | {one['users']} "
            f"| {one['requests']} | {one['errors']} | {read['p50']} / {read['p95']} ms "
            f"| {write['p50']} / {write['p95']} ms |"
        )
    lines += ["", "| Slowest routes, calm | Count | p50 | p95 |", "|---|---|---|---|"]
    routes = report["parts"].get("calm", {"routes": {}})["routes"]
    for route, one in sorted(routes.items(), key=lambda item: -item[1]["p95"])[:8]:
        lines.append(f"| `{route}` | {one['count']} | {one['p50']} ms | {one['p95']} ms |")
    lines += ["", "| One request | Database statements | Bytes |", "|---|---|---|"]
    for name, work in report["work"].items():
        lines.append(f"| {name} | {work['statements']} | {work['bytes']:,} |")
    if report["wrong"]:
        lines += ["", "What is wrong:", "", *(f"- {one}" for one in report["wrong"])]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def measure(stack: Stack, name: str, films: list[str], args: argparse.Namespace) -> Result:
    if name == "no-render-worker":
        stack.kill("worker")
    if name == "no-redis":
        stack.kill("redis")
    with stack.shooting() if name == "shoot" else contextlib.nullcontext():
        result = asyncio.run(let_people_in(stack, name, films, args.users, args.seconds))
    if name == "no-render-worker":
        stack.start_worker()
    if name == "no-redis":
        stack.start_redis()
    stack.until_ready()
    return result


def run(args: argparse.Namespace) -> int:
    known = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    args.output.mkdir(parents=True, exist_ok=True)
    here = pace()
    slower_here = max(1.0, here / known["pace"]) if known else 1.0
    wrong: list[str] = []
    report: dict[str, Any] = {"pace": here, "slower_here": round(slower_here, 3), "parts": {}}
    with tempfile.TemporaryDirectory(prefix="studio-speed-") as folder:
        stack = Stack(args.dsn, Path(folder), args.root)
        try:
            stack.start()
            template = stack.begin_film()
            stack.finish_film(template)
            report["library"] = stack.fill(template, args.productions)
            films = [f"prod-speed-{n:06d}" for n in range(1, args.productions + 1) if n % 40]
            report["work"] = count_work(stack, films[6])  # one of the longest films
            asyncio.run(let_people_in(stack, "warm-up", films, 5, 5))
            for name in args.scenarios:
                base = known.get("parts", {}).get(name)
                for attempt in (1, 2):
                    found = measure(stack, name, films, args).numbers()
                    problems = misses(found, base, slower_here)
                    if not problems:
                        break
                    print(f"{name}, try {attempt}: {'; '.join(problems)}", flush=True)
                report["parts"][name] = found
                wrong += [f"{name}: {problem}" for problem in problems]
        finally:
            stack.close()
    wrong += more_work(report["work"], known.get("work", {}))
    report["wrong"] = wrong
    (args.output / "speed-report.json").write_text(json.dumps(report, indent=2) + "\n")
    summary = as_markdown(report)
    (args.output / "speed-report.md").write_text(summary)
    print(summary)
    if to := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(to, "a", encoding="utf-8") as page:
            page.write(summary)
    if args.keep_as_baseline:
        kept = {
            "pace": here,
            "parts": {
                name: {key: one[key] for key in ("users", *KINDS)}
                for name, one in report["parts"].items()
            },
            "work": report["work"],
        }
        BASELINE.write_text(json.dumps(kept, indent=2) + "\n")
        print(f"kept as {BASELINE.relative_to(ROOT)}")
    return 1 if wrong else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dsn", default=os.environ.get("STUDIO_PG_TEST_DSN", ""))
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=30, help="for each part")
    parser.add_argument("--productions", type=int, default=1000)
    parser.add_argument("--scenarios", nargs="+", choices=SCENARIOS, default=list(SCENARIOS))
    parser.add_argument("--output", type=Path, default=ROOT / "output" / "speed")
    parser.add_argument("--root", type=Path, default=ROOT, help="another checkout to measure")
    parser.add_argument("--keep-as-baseline", action="store_true")
    args = parser.parse_args(argv)
    if not args.dsn:
        parser.error("name a PostgreSQL server with --dsn or STUDIO_PG_TEST_DSN")
    return args


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
