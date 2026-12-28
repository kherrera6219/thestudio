"""The list of event topics is the one the orchestrator writes to."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_topics_are_the_ones_the_code_uses() -> None:
    text = (ROOT / "protocol" / "topics.yaml").read_text(encoding="utf-8")
    listed = {line.strip()[2:] for line in text.splitlines() if line.strip().startswith("- ")}
    code = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "services" / "orchestrator" / "orchestrator").rglob("*.py")
    )
    used = set(re.findall(r'"(agent\.[a-z.]+)"', code))

    assert listed == {"agent.heartbeat", "agent.state.changed"}
    assert listed <= used, "a topic that nothing sends does not belong in the list"
