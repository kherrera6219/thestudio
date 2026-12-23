"""The local certificates must pass Python's strict checks (on by default since 3.13)."""

from __future__ import annotations

import importlib.util
import shutil
import ssl
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "generate_dev_tls_certs.sh"

needs_openssl = pytest.mark.skipif(
    not (shutil.which("sh") and shutil.which("openssl")), reason="openssl is not installed"
)


def _handshake(certs: Path, base: str, hostname: str) -> None:
    """Do an in-memory TLS handshake; raises when the client refuses the certificate."""
    server_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_context.load_cert_chain(certs / f"{base}.crt", certs / f"{base}.key")
    client_context = ssl.create_default_context(cafile=str(certs / "ca.crt"))
    assert client_context.verify_flags & ssl.VERIFY_X509_STRICT
    to_client, to_server = ssl.MemoryBIO(), ssl.MemoryBIO()
    server = server_context.wrap_bio(to_server, to_client, server_side=True)
    client = client_context.wrap_bio(to_client, to_server, server_hostname=hostname)
    waiting = [client, server]
    for _ in range(10):
        for side in list(waiting):
            try:
                side.do_handshake()
                waiting.remove(side)
            except ssl.SSLWantReadError:
                pass
        if not waiting:
            return
    raise AssertionError("the handshake did not finish")


def _generate(cwd: Path) -> str:
    return subprocess.run(
        ["sh", str(SCRIPT)], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


@needs_openssl
def test_shell_script_makes_certificates_python_accepts(tmp_path) -> None:
    _generate(tmp_path)
    local = tmp_path / "deploy" / ".local"
    _handshake(local / "redis-certs", "redis", "redis")
    _handshake(local / "postgres-certs", "server", "postgres")
    kept = (local / "redis-certs" / "ca.crt").read_bytes()
    assert "already exist" in _generate(tmp_path)
    assert (local / "redis-certs" / "ca.crt").read_bytes() == kept


@needs_openssl
def test_shell_script_replaces_an_old_ca(tmp_path) -> None:
    _generate(tmp_path)
    redis = tmp_path / "deploy" / ".local" / "redis-certs"
    subprocess.run(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=old"),
            *("-keyout", str(tmp_path / "old.key"), "-out", str(redis / "ca.crt")),
        ],
        check=True,
        capture_output=True,
    )
    with pytest.raises(ssl.SSLCertVerificationError):
        _handshake(redis, "redis", "redis")
    assert "Generated" in _generate(tmp_path)
    _handshake(redis, "redis", "redis")


def test_postgres_script_makes_certificates_python_accepts(tmp_path, monkeypatch) -> None:
    path = ROOT / "scripts" / "generate_postgres_tls_certs.py"
    spec = importlib.util.spec_from_file_location("generate_postgres_tls_certs", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "CERT_DIR", tmp_path)
    monkeypatch.setattr(module.sys, "argv", ["x", "--force"])
    assert module.main() == 0
    _handshake(tmp_path, "server", "postgres")
