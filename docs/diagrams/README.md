# theStudio Diagrams

Document number: TS-2.04
Document version: 2.0
Last updated: 2026-12-21
Status: Canonical
Audience: Developers and operators

Standalone Mermaid sources for theStudio's architecture diagrams, in C4 style. They are
embedded and explained in [`../ARCHITECTURE_DIAGRAMS.md`](../ARCHITECTURE_DIAGRAMS.md).

| File | Shows |
|---|---|
| [`01_system_context.mermaid`](01_system_context.mermaid) | Who uses theStudio and which outside services it calls. |
| [`02_container_architecture.mermaid`](02_container_architecture.mermaid) | The services in the `thestudio` Compose project and their networks. |
| [`03_component_orchestrator.mermaid`](03_component_orchestrator.mermaid) | Routes, studio services, the pure domain layer, storage and background tasks. |
| [`04_component_api_gateway.mermaid`](04_component_api_gateway.mermaid) | Auth, rate limits, screening, routers and the live stream. |
| [`05_component_protocol_bus.mermaid`](05_component_protocol_bus.mermaid) | Lanes, validation and the Redis streams behind them. |
| [`06_production_lifecycle_sequence.mermaid`](06_production_lifecycle_sequence.mermaid) | A production from idea to delivery, with the person's decisions. |
| [`07_studio_roster.mermaid`](07_studio_roster.mermaid) | The 38 roles: Producer, Director, four departments with a head and a reviewer, and the support ring. |
| [`08_data_information_flow.mermaid`](08_data_information_flow.mermaid) | What the orchestrator stores where. |
| [`09_security_trust_boundaries.mermaid`](09_security_trust_boundaries.mermaid) | Keys, auth zones, TLS and the isolated render network. |
| [`10_deployment_infrastructure.mermaid`](10_deployment_infrastructure.mermaid) | The base Compose file and its overlays. |

## Viewing and editing

- GitHub renders Mermaid blocks in Markdown; the embedded copies are on `ARCHITECTURE_DIAGRAMS.md`.
- VS Code: a Mermaid preview extension.
- [mermaid.live](https://mermaid.live) to render and export PNG or SVG.

Keep each file and its embedded copy in step. Rules: [`../DIAGRAM_STANDARDS.md`](../DIAGRAM_STANDARDS.md).
