# Step 01 — Prerequisites and Clone

Document number: TS-1.02
Document version: 2.2
Last updated: 2027-01-01
Status: Canonical
Audience: Operators and developers

This step checks your machine, clones theStudio and installs the host tools used for the
environment check, tests and the console.

---

## 1. Machine

| | Minimum | Recommended |
|---|---|---|
| **OS** | Windows 10/11 x64 with WSL 2, Ubuntu 22.04+, or macOS 14+ | Windows 11 with WSL 2, or Ubuntu 24.04 |
| **CPU** | 4 cores | 8 cores |
| **RAM** | 16 GB | 32 GB (give Docker Desktop at least 10 GB) |
| **Disk** | 30 GB free | 60 GB or more: rendered takes and masters add up, especially for episodes and features |

On Windows, give WSL 2 enough memory in `%USERPROFILE%\.wslconfig` (`memory=10GB` or more).

## 2. Software

| Tool | Version | Check |
|---|---|---|
| Git | 2.40+ | `git --version` |
| Docker and Compose | Docker 24+, Compose v2.20+ | `docker --version`, `docker compose version` |
| Python | 3.15+ | `python --version` |
| Node.js and npm | Node 26 recommended, 24 or newer works; npm 10+ | `node --version`, `npm --version` |
| GNU Make (optional on Windows) | any | `make --version` |

FFmpeg is not needed on the host: rendering runs inside the `render-worker` container.

On Windows, start Docker Desktop and use Linux containers (WSL 2 backend).

## 3. Clone

**Windows (PowerShell):**

```powershell
New-Item -ItemType Directory -Force -Path C:\software | Out-Null
Set-Location C:\software
git clone https://github.com/kherrera6219/thestudio.git
Set-Location C:\software\thestudio
git status -sb
```

**macOS / Linux:**

```bash
mkdir -p ~/workspace && cd ~/workspace
git clone https://github.com/kherrera6219/thestudio.git
cd thestudio
git status -sb
```

`.gitignore` already hides `.env`, `.venv/`, `deploy/.local/` (certificates),
`deploy/c2pa/*.pem` and `apps/mission-control/node_modules/`.

## 4. Python virtual environment

The services run in Docker, but the host `.venv` runs `scripts/check_env.py`, the tests and
the documentation and OpenAPI checks.

**Windows:**

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\pip install -r services/api-gateway/requirements.txt -r services/orchestrator/requirements.txt
```

**macOS / Linux:**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pip install -r services/api-gateway/requirements.txt -r services/orchestrator/requirements.txt
```

To run every service's tests on the host, also install
`services/render-worker/requirements.txt`, `services/protocol-bus-mcp/requirements.txt` and
`services/dashboard/requirements.txt`.

If you had a venv from Python 3.14 or older (theStudio's runtime before 2027-01-01), delete `.venv`
and create it again with 3.15.

## 5. Console packages

```powershell
npm --prefix apps/mission-control ci
npm --prefix apps/mission-control run lint
```

Both should exit `0`.

## Checklist

- [ ] Cloned `https://github.com/kherrera6219/thestudio.git` on `main`
- [ ] `docker info` exits `0`
- [ ] `.venv` on Python 3.15 with `ruff` and `pytest` available
- [ ] `npm ci` and `npm run lint` in `apps/mission-control` exit `0`

**Next step:** [Step 02 — Environment and secrets](02-environment-and-secrets.md)
