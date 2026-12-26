# Step 03 — TLS Certificates

Document number: TS-1.04
Document version: 2.2
Last updated: 2026-12-26
Status: Canonical
Audience: Operators and developers

The services talk to PostgreSQL with `sslmode=verify-full` and to Redis over `rediss://`
with certificate checks. Before the first start, make a local certificate authority and the
server certificates.

---

## 1. Generate the certificates

**Windows (PowerShell):** runs OpenSSL in a throwaway Alpine container, so OpenSSL does not
need to be installed.

```powershell
powershell -ExecutionPolicy Bypass -File scripts/generate_dev_tls_certs.ps1
# or: make tls-certs
```

**macOS / Linux:** needs `openssl` on the host.

```bash
sh scripts/generate_dev_tls_certs.sh
```

The files land in:

- `deploy/.local/postgres-certs/` (`ca.crt`, `server.crt`, `server.key`)
- `deploy/.local/redis-certs/` (`ca.crt`, `redis.crt`, `redis.key`)

`deploy/.local/` is ignored by git. Never commit it.

The certificates last 825 days. The installed desktop app renews its own; here you run the script
again. The scripts keep existing certificates, except old ones whose certificate authority lacks
the key usage extension. Python 3.14 refuses those, so the scripts make them again. To
replace good certificates too, pass `-Force` (PowerShell) or `--force` (shell). After new
files are made, restart `postgres`, `pgbouncer` and `redis` so they load them.

## 2. Optional: a C2PA signer

Masters can carry signed C2PA Content Credentials. This is optional and can be done any
time; see section 6 of [Step 05](05-first-production.md) and
[`../../deploy/c2pa/README.md`](../../deploy/c2pa/README.md).

## Checklist

- [ ] `deploy/.local/postgres-certs/` and `deploy/.local/redis-certs/` exist

**Next step:** [Step 04 — Launch and verify](04-launch-and-verify-stack.md)
