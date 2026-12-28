"""The mark on cost messages is a stored word: messages on the bus carry it."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "orchestrator"))

from orchestrator import protocol_bus_emissions as pbe


def test_the_mark_stays_the_same() -> None:
    assert pbe.EMISSION_KEY == "emission"
    assert pbe.PBLA_TRAFFIC_TELEMETRY == "pbla_traffic_telemetry"
