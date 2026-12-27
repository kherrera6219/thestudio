"""Print what the OWASP ZAP scan found, highest risk first, so that the job's log says it.

python scripts/show_zap_findings.py reports/zap/zap-report.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_EXAMPLES = 5
_DETAILS = ("param", "attack", "evidence", "otherinfo")


def lines(report: dict[str, Any]) -> list[str]:
    """One line for each finding from Medium up, each with some places where it was seen."""
    alerts = [alert for site in report["site"] for alert in site["alerts"]]
    found = []
    for alert in sorted(alerts, key=lambda alert: -int(alert["riskcode"])):
        if int(alert["riskcode"]) < 2:
            continue
        found.append(f"{alert['riskdesc']}: {alert['alert']} ({alert['count']} places)")
        for place in alert["instances"][:_EXAMPLES]:
            details = [f"{name}={place[name]!r}"[:300] for name in _DETAILS if place.get(name)]
            found.append(f"  {place['method']} {place['uri']} {' '.join(details)}")
    return found or ["nothing of medium or high risk"]


if __name__ == "__main__":
    print("\n".join(lines(json.loads(Path(sys.argv[1]).read_text("utf-8")))))
