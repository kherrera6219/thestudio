# License Strategy

Document number: TS-8.04
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Maintainers, contributors, partners, evaluators, legal review

theStudio is fully open source under the permissive [MIT License](../LICENSE).

---

## Current State

The repository's root `LICENSE` file contains the standard, unmodified MIT License text.

Under the MIT License, anyone is granted permission, free of charge, to:
- **Use**: Run theStudio for personal, academic, research, internal organizational, or commercial purposes without licensing fees.
- **Modify**: Freely adapt, refactor, extend, or build derivative works on top of the codebase.
- **Distribute & Sublicense**: Share, publish, redistribute, or embed the software in proprietary or commercial offerings.
- **No Network Copyleft**: Unlike copyleft licenses (e.g. GPL, AGPL), the MIT License does not require source code disclosure when running the software as a networked service or SaaS.

The only condition is that the copyright notice and permission notice are included in all copies or substantial portions of the Software.

---

## Third-Party Licenses

theStudio depends on a set of third-party open-source components (FastAPI, Next.js, Redis, PostgreSQL, Qdrant, SeaweedFS, etc.). Their respective open-source licenses apply independently. Automated SBOM generation (SPDX and CycloneDX) and license-compliance scanning in CI ensure that transitive dependencies remain compliant with permissive open-source guidelines.

---

## Trademark and Naming

The MIT License grants copyright permissions to the code and documentation; it does not grant trademark rights. The name "theStudio" and any associated logos are reserved project identifiers. Forks and independent distributions should not represent themselves as the official theStudio release.

theStudio began as a copy of theFactory, which is also MIT-licensed by the same author; the copyright notice in [../LICENSE](../LICENSE) covers both.

## Generated media

The MIT License covers theStudio's code and documentation only. Media generated with it is governed by the AI providers' terms (for example output ownership and use restrictions) and the law where it is used; see [TERMS_OF_SERVICE.md](TERMS_OF_SERVICE.md). Bundled third-party tools used at render time, such as FFmpeg and c2pa-python, keep their own licences.
