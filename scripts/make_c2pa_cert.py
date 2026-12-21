#!/usr/bin/env python3
"""Make a local C2PA signing certificate for the render worker.

Writes ``chain.pem`` (signer certificate, then a local CA) and ``key.pem``
(the signer's private key) into ``deploy/c2pa/`` by default. The render worker
signs every master with them once they are mounted at ``/run/c2pa``.

This certificate is for development and private use. A verifier shows a file
signed with it as valid but from an untrusted signer. For public trust, buy a
signing certificate from a CA on the C2PA trust list and put its chain and key
in the same two files.

The files are ignored by git (``*.pem``). Never commit them.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "deploy" / "c2pa"


def _name(common: str, org: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, common),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, org),
        ]
    )


def make(org: str, days: int) -> tuple[bytes, bytes]:
    """Return (chain PEM, signer key PEM)."""
    now = dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = _name(f"{org} local C2PA CA", org)
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=days + 1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (
        x509.CertificateBuilder()
        .subject_name(_name(f"{org} render signer", org))
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    chain = leaf.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(
        serialization.Encoding.PEM
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    return chain, key_pem


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_DIR, help="output folder")
    parser.add_argument("--org", default="theStudio", help="organization name in the certificate")
    parser.add_argument("--days", type=int, default=825, help="how long the signer is valid")
    parser.add_argument("--force", action="store_true", help="replace existing files")
    args = parser.parse_args(argv)
    chain_path, key_path = args.out / "chain.pem", args.out / "key.pem"
    if not args.force and (chain_path.exists() or key_path.exists()):
        print(f"{args.out} already has a signer; pass --force to replace it", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    chain, key = make(args.org, args.days)
    chain_path.write_bytes(chain)
    key_path.write_bytes(key)
    os.chmod(key_path, 0o600)
    print(f"wrote {chain_path} and {key_path}")
    if os.name != "nt":
        print(
            f"Linux hosts: the render worker runs as uid 10001; run `sudo chown 10001 {key_path}`"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
