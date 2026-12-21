# C2PA signer

Document number: TS-5.10
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical

The render worker signs every master with Content Credentials when this folder
holds `chain.pem` (signer certificate, then its CA) and `key.pem` (the signer's
private key). It is mounted read-only at `/run/c2pa`.

- Local signer: `python scripts/make_c2pa_cert.py`. Verifiers show files signed
  with it as valid, from an untrusted signer.
- Public trust: put a certificate from a CA on the C2PA trust list here instead.
- Linux hosts: the worker runs as uid 10001, so `sudo chown 10001 deploy/c2pa/key.pem`.
- Another folder: set `STUDIO_C2PA_DIR`.

`*.pem` is ignored by git. Never commit these files.
