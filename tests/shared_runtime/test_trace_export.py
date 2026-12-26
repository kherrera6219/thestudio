"""Tracing without Jaeger, which is the normal case on a PC: quiet, and back by itself."""

from __future__ import annotations

import logging
import socket

import pytest

pytest.importorskip("opentelemetry.exporter.otlp.proto.http.trace_exporter")

from opentelemetry.sdk.trace.export import SpanExportResult

from shared_runtime import trace_export


class _Sender:
    def __init__(self) -> None:
        self.sent: list[object] = []

    def export(self, spans):
        self.sent.append(spans)
        return SpanExportResult.SUCCESS

    def force_flush(self, _timeout: int) -> bool:
        return True

    def shutdown(self) -> None:
        self.sent.append("closed")


def test_traces_are_dropped_quietly_until_jaeger_is_there(caplog) -> None:
    now, there, looked = [0.0], [None], []
    sender = _Sender()

    def look(address: str) -> bool | None:
        looked.append(address)
        return there[0]

    exporter = trace_export.QuietExporter(
        "http://jaeger:4318/v1/traces", sends=sender, there=look, clock=lambda: now[0]
    )
    with caplog.at_level(logging.DEBUG):
        for _ in range(20):
            now[0] += 1
            assert exporter.export(["span"]) is SpanExportResult.SUCCESS
        assert sender.sent == []
        assert len(looked) == 1
        assert [record.levelname for record in caplog.records] == ["INFO"]

        there[0] = True  # somebody starts it
        now[0] += trace_export.LOOK_AGAIN_SECONDS
        exporter.export(["later"])
        exporter.export(["last"])
    assert sender.sent == [["later"], ["last"]]
    assert len(caplog.records) == 2
    assert exporter.force_flush()
    exporter.shutdown()
    assert sender.sent[-1] == "closed"


def test_not_installed_and_not_answering_are_told_apart() -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        address = f"http://127.0.0.1:{listener.getsockname()[1]}/v1/traces"
        assert trace_export.answers(address) is True
    assert trace_export.answers(address) is False
    assert trace_export.answers("http://jaeger.invalid:4318/v1/traces") is None


@pytest.mark.parametrize(
    "module",
    [
        "orchestrator.tracing",
        "api_gateway.tracing",
        "protocol_bus.tracing",
        "dashboard.tracing",
    ],
)
def test_every_service_uses_it(module: str) -> None:
    from pathlib import Path

    package, name = module.split(".")
    root = Path(__file__).resolve().parents[2] / "services"
    text = next(root.glob(f"*/{package}/{name}.py")).read_text()
    assert "BatchSpanProcessor(QuietExporter(endpoint))" in text
