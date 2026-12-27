"""Make one real 15-second short through the gateway, for at most a few dollars.

This SPENDS MONEY when the stack uses real providers. A person starts it from
``.github/workflows/paid-smoke.yml`` (docs/runbooks/paid_smoke_runbook.md). It prices the
film before the first paid call and refuses when the price is above the cap, never makes a
failed film again, and always writes a spend report. Exit code 0 means that a finished film
came out for no more than the cap.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "services" / "orchestrator"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from orchestrator.studio.cost import Rates, estimate_from_runtime  # noqa: E402
from orchestrator.studio_intake import DEFAULT_STUDIO_RATES  # noqa: E402

RUNTIME_S = 15
MAX_CAP_USD = 6.0
# Complete from the start, so the film can be priced before a model is asked anything.
BRIEF: dict[str, Any] = {
    "logline": "A small paper boat drifts across a rain puddle and reaches the far side.",
    "synopsis": "The boat sets off, a gust turns it around, and it lands softly on a leaf.",
    "content_type": "narrative",
    "visual_style": "stylized",
    "target_runtime_s": RUNTIME_S,
    "tier": "short",
    "platforms": ["youtube_shorts"],
    "tone": "calm and hopeful",
    "audience": "anyone",
    "characters": [{"name": "Paper boat", "description": "a small folded white paper boat"}],
    "locations": ["a quiet street after rain"],
}
MESSAGE = (
    f"Make this exactly as the brief says: {RUNTIME_S} seconds, one paper boat, one street, "
    "no people and no spoken words. Do not add anything."
)


class SmokeFailed(Exception):
    """The smoke must stop here; the message says why."""


class Smoke:
    """One run: the calls to the gateway, and what is known about the money so far."""

    def __init__(
        self,
        client: httpx.Client,
        *,
        cap_usd: float,
        allow_sample: bool = False,
        timeout_s: float = 2700.0,
        poll_s: float = 10.0,
    ) -> None:
        self.client = client
        self.cap_usd = cap_usd
        self.allow_sample = allow_sample
        self.timeout_s = timeout_s
        self.poll_s = poll_s
        self.pid = ""
        self.master = b""
        self.spend_before: dict[str, Any] = {}
        self.report: dict[str, Any] = {
            "result": "failed",
            "reason": "the smoke did not get to the end",
            "started_at": datetime.now(UTC).isoformat(),
            "production_id": None,
            "cap_usd": cap_usd,
            "estimates_usd": {},
            "actual_usd": 0.0,
            "items": [],
        }

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        """One request, sent once: a paid step must not run twice by accident."""
        try:
            answer = self.client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise SmokeFailed(f"{method} {path}: {type(exc).__name__}: {exc}") from exc
        if answer.status_code >= 400:
            raise SmokeFailed(f"{method} {path}: {answer.status_code} {answer.text[:500]}")
        return answer

    def get(self, path: str) -> Any:
        return self.call("GET", path).json()

    def step(self, name: str, **body: Any) -> Any:
        print(f"{name}...", flush=True)
        return self.call("POST", f"/v1/productions/{self.pid}/{name}", json=body).json()

    def check_estimate(self, which: str, amount: Any) -> None:
        """Note an estimate, and stop when it is missing or above the cap."""
        if not isinstance(amount, int | float):
            raise SmokeFailed(f"the {which} estimate is missing; nothing more was started")
        self.report["estimates_usd"][which] = round(float(amount), 2)
        print(f"Estimate ({which}): ${amount:.2f}. Cap: ${self.cap_usd:.2f}.", flush=True)
        if amount > self.cap_usd:
            raise SmokeFailed(
                f"the {which} estimate ${amount:.2f} is above the ${self.cap_usd:.2f} cap; "
                "nothing more was started"
            )

    def preflight(self) -> None:
        """Everything that can be checked for free."""
        self.spend_before = self.get("/v1/studio/spend")
        monthly = self.spend_before.get("monthly_cap_usd")
        if monthly is None or monthly > self.cap_usd:
            raise SmokeFailed(
                f"the stack's monthly cap is {monthly}; start it with "
                f"STUDIO_MONTHLY_CAP_USD={self.cap_usd:g} or less"
            )
        providers = self.get("/v1/studio/providers")
        provider = self.report["provider"] = providers.get("provider")
        if provider == "sample":
            if not self.allow_sample:
                raise SmokeFailed("the stack is in sample mode, so this would prove nothing")
            rates = {}
        elif provider == "gemini":
            if not providers.get("key_in_environment"):
                raise SmokeFailed("the stack has no Gemini key")
            # The gateway leaves some prices out; those are the studio's defaults.
            rates = {**DEFAULT_STUDIO_RATES, **providers["rates"]}
        else:
            raise SmokeFailed(f"the media provider is {provider}, not a real one")
        price = estimate_from_runtime(
            RUNTIME_S,
            Rates.from_mapping(rates),
            characters=len(BRIEF["characters"]),
            locations=len(BRIEF["locations"]),
        )
        self.check_estimate("before the first call", price.total_usd)
        self.report["estimate_lines_usd"] = price.lines

    def write(self) -> None:
        """The brief, the rights review, the lock with its cap, and the script."""
        title = f"Paid smoke {datetime.now(UTC):%Y-%m-%d %H%M}"
        body = {"title": title, "tier": "short", "brief": BRIEF}
        made = self.call("POST", "/v1/productions", json=body).json()
        self.pid = self.report["production_id"] = made["production_id"]
        self.report["sample"] = bool((made.get("metadata") or {}).get("sample"))
        if self.report["sample"] and not self.allow_sample:
            raise SmokeFailed("this is a sample film, so it would prove nothing")
        if made.get("brief_issues"):
            raise SmokeFailed(f"the brief is not complete: {made['brief_issues']}")

        turn = self.step("producer", message=MESSAGE)
        if turn.get("source") != "model":
            raise SmokeFailed("no language model answered as the Producer; check the keys")
        if turn.get("brief_issues"):
            raise SmokeFailed(f"the Producer left the brief open: {turn['brief_issues']}")
        if (turn.get("brief") or {}).get("target_runtime_s") != RUNTIME_S:
            raise SmokeFailed("the Producer changed the length of the film")
        self.check_estimate("brief", (turn.get("estimate") or {}).get("total_usd"))

        review = self.step("rights-review")
        if not review.get("clear"):
            raise SmokeFailed(f"the rights review is not clear: {json.dumps(review)[:500]}")
        self.step("lock-brief", cost_cap_usd=self.cap_usd)
        script = self.step("script")
        if script.get("estimate"):
            self.check_estimate("shot list", script["estimate"].get("total_usd"))
        if script.get("status") != "ready":
            raise SmokeFailed(f"the script is not ready to film: {script.get('status')}")
        if script.get("source") != "model":
            raise SmokeFailed("no language model wrote the script; check the keys")

    def film(self) -> None:
        """One run of the studio. What stops it, stops the smoke: nothing is started again."""
        self.step("produce")
        until = time.monotonic() + self.timeout_s
        while (state := self.get(f"/v1/productions/{self.pid}/produce"))["running"]:
            if time.monotonic() > until:
                raise SmokeFailed(f"the film was not finished after {self.timeout_s:.0f} s")
            spent = self.get("/v1/studio/spend")
            print(f"  filming; ${self._committed(spent):.2f} spent or reserved", flush=True)
            time.sleep(self.poll_s)
        if state["status"] != "in_review":
            why = json.dumps(state.get("pipeline") or {})[:1500]
            raise SmokeFailed(f"the run stopped before a cut was finished: {why}")

    def check_master(self) -> None:
        masters = self.get(f"/v1/productions/{self.pid}/masters")["masters"]
        if not masters:
            raise SmokeFailed("there is no master")
        master = masters[0]
        self.report["master"] = {
            key: master.get(key) for key in ("asset_id", "duration_s", "width", "height")
        }
        path = f"/v1/productions/{self.pid}/assets/{master['asset_id']}/content"
        self.master = self.call("GET", path).content
        self.report["master"]["bytes"] = len(self.master)
        if not self.master:
            raise SmokeFailed("the master is empty")
        if issues := (master.get("metadata") or {}).get("technical_issues"):
            raise SmokeFailed(f"the master failed its technical check: {issues}")
        if abs(float(master.get("duration_s") or 0) - RUNTIME_S) > 5:
            raise SmokeFailed(f"the master is {master.get('duration_s')} s long")

    def _committed(self, spend: dict[str, Any]) -> float:
        """Settled and reserved money since the start; a reservation can still be billed."""

        def total(of: dict[str, Any]) -> float:
            return float(of.get("settled_usd") or 0) + float(of.get("reserved_usd") or 0)

        return max(0.0, total(spend) - total(self.spend_before))

    def count_spend(self) -> None:
        """What was spent, item by item, from the studio's own records."""
        if not self.pid:
            return
        spend = self.get("/v1/studio/spend")
        production = self.get(f"/v1/productions/{self.pid}")
        self.report["final_status"] = production.get("status")
        self.report["reserved_usd"] = float(spend.get("reserved_usd") or 0)
        actual = max(self._committed(spend), float(production.get("cost_actual_usd") or 0))
        self.report["actual_usd"] = round(actual, 4)
        assets = self.get(f"/v1/productions/{self.pid}/assets?limit=1000")["assets"]
        items = [
            {
                "item": f"{asset.get('kind')}: {asset.get('role') or '-'}",
                "shot": asset.get("shot_id"),
                "provider": asset.get("provider"),
                "model": asset.get("model"),
                "usd": round(float(asset.get("cost_usd") or 0), 4),
            }
            for asset in assets
            if asset.get("provider") not in {None, "", "render-worker"}
        ]
        # The studio records text calls and jobs that left no file as money only.
        rest = round(actual - sum(item["usd"] for item in items), 4)
        items.append(
            {
                "item": "writing, reviews and jobs without a file",
                "shot": None,
                "provider": "text models",
                "model": None,
                "usd": rest,
            }
        )
        self.report["items"] = items

    def run(self) -> bool:
        """The whole smoke. The spend is counted whatever happens."""
        try:
            self.preflight()
            self.write()
            self.film()
            self.check_master()
            self.report.update(result="passed", reason="")
        except SmokeFailed as exc:
            self.report["reason"] = str(exc)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            self.report["reason"] = f"an answer could not be read: {exc!r}"
        except KeyboardInterrupt:
            self.report["reason"] = "stopped by hand"
        try:
            self.count_spend()
        except (SmokeFailed, KeyError, TypeError, ValueError, AttributeError) as exc:
            self._fail(f"the spend could not be read, so check the providers' own pages: {exc}")
        if self.report["actual_usd"] > self.cap_usd:
            self._fail(f"${self.report['actual_usd']:.2f} was spent, above the cap")
        self.report["finished_at"] = datetime.now(UTC).isoformat()
        return bool(self.report["result"] == "passed")

    def _fail(self, why: str) -> None:
        self.report["result"] = "failed"
        self.report["reason"] = "; ".join(filter(None, [self.report["reason"], why]))


def as_markdown(report: dict[str, Any]) -> str:
    """The report for a person."""
    lines = [
        f"# Paid smoke: {report['result']}",
        "",
        *([f"**Why:** {report['reason']}", ""] if report["reason"] else []),
        *(["Sample mode: nothing here cost money.", ""] if report.get("sample") else []),
        f"- Production: {report['production_id'] or 'none was made'}",
        f"- Cap: ${report['cap_usd']:.2f}",
        *(f"- Estimate, {k}: ${v:.2f}" for k, v in report["estimates_usd"].items()),
        f"- **Actual: ${report['actual_usd']:.2f}**",
        "",
        "| Item | Shot | Provider | Model | USD |",
        "|---|---|---|---|---|",
    ]
    for item in report["items"]:
        cells = [item["item"], item["shot"], item["provider"], item["model"]]
        lines.append(f"| {' | '.join(str(c or '-') for c in cells)} | {item['usd']:.4f} |")
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8200")
    parser.add_argument("--cap-usd", type=float, default=MAX_CAP_USD)
    parser.add_argument("--output-dir", type=Path, default=Path("reports/paid-smoke"))
    parser.add_argument("--timeout-seconds", type=float, default=2700.0)
    parser.add_argument("--poll-seconds", type=float, default=10.0)
    parser.add_argument(
        "--allow-sample", action="store_true", help="accept a free sample-mode stack (a rehearsal)"
    )
    args = parser.parse_args(argv)
    if not 0 < args.cap_usd <= MAX_CAP_USD:
        parser.error(f"--cap-usd must be above 0 and at most {MAX_CAP_USD:g}")
    return args


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    args = parse_args(argv)
    key = os.getenv("INTERNAL_SERVICE_API_KEY", "").strip()
    if not key:
        print("Set INTERNAL_SERVICE_API_KEY to the stack's own key.", file=sys.stderr)
        return 2
    (args.output_dir / "master.mp4").unlink(missing_ok=True)  # an earlier run's film
    # A script is one held request; the gateway itself waits ten minutes for it.
    with httpx.Client(
        base_url=args.base_url, headers={"x-api-key": key}, timeout=660.0, transport=transport
    ) as client:
        smoke = Smoke(
            client,
            cap_usd=args.cap_usd,
            allow_sample=args.allow_sample,
            timeout_s=args.timeout_seconds,
            poll_s=args.poll_seconds,
        )
        try:
            passed = smoke.run()
        finally:
            args.output_dir.mkdir(parents=True, exist_ok=True)
            text = as_markdown(smoke.report)
            (args.output_dir / "spend-report.json").write_text(json.dumps(smoke.report, indent=2))
            (args.output_dir / "spend-report.md").write_text(text, encoding="utf-8")
            if smoke.master:
                (args.output_dir / "master.mp4").write_bytes(smoke.master)
            print(text)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
