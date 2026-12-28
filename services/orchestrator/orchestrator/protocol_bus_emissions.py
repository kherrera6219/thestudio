"""The mark on the cost messages that go to the Protocol Bus.

The bus also carries messages that ask for something. A reader of the same lane
sees this mark in the message and knows that it is only a report.
"""

from __future__ import annotations

EMISSION_KEY = "emission"  # the name of the field in rho.metadata
PBLA_TRAFFIC_TELEMETRY = "pbla_traffic_telemetry"
