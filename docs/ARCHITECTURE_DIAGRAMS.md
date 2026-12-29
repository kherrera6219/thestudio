# Architecture Diagrams

Document number: TS-2.03
Document version: 2.6
Last updated: 2026-12-29
Status: Canonical
Audience: Developers, operators, and maintainers

The canonical diagrams for theStudio. Each one is also kept as a standalone `.mermaid` file in
[`diagrams/`](diagrams/README.md); this page embeds the same source so GitHub renders it. The
narrative is in [ARCHITECTURE.md](ARCHITECTURE.md) and the flows in
[ARCHITECTURE_DATA_FLOWS.md](ARCHITECTURE_DATA_FLOWS.md).

`scripts/validate_documentation.py` fails if the roster diagram misses a role from
`studio/roster.py` or if any diagram mentions removed factory parts.

## Diagram catalog

| Diagram | File | Shows |
|---|---|---|
| [System context](#system-context) | [`01_system_context.mermaid`](diagrams/01_system_context.mermaid) | Who uses theStudio and which outside services it calls. |
| [Containers](#containers) | [`02_container_architecture.mermaid`](diagrams/02_container_architecture.mermaid) | The services in the `thestudio` Compose project and their networks. |
| [Orchestrator components](#orchestrator-components) | [`03_component_orchestrator.mermaid`](diagrams/03_component_orchestrator.mermaid) | Routes, studio services, the pure domain layer, storage and background tasks. |
| [API gateway components](#api-gateway-components) | [`04_component_api_gateway.mermaid`](diagrams/04_component_api_gateway.mermaid) | Auth, rate limits, screening, routers and the live stream. |
| [Protocol bus](#protocol-bus) | [`05_component_protocol_bus.mermaid`](diagrams/05_component_protocol_bus.mermaid) | Lanes, validation and the Redis streams behind them. |
| [Production sequence](#production-sequence) | [`06_production_lifecycle_sequence.mermaid`](diagrams/06_production_lifecycle_sequence.mermaid) | A production from idea to delivery, with the person's decisions. |
| [Studio roster](#studio-roster) | [`07_studio_roster.mermaid`](diagrams/07_studio_roster.mermaid) | The 38 roles: Producer, Director, four departments with a head and a reviewer, and the support ring. |
| [Data plane](#data-plane) | [`08_data_information_flow.mermaid`](diagrams/08_data_information_flow.mermaid) | What the orchestrator stores where. |
| [Security and trust boundaries](#security-and-trust-boundaries) | [`09_security_trust_boundaries.mermaid`](diagrams/09_security_trust_boundaries.mermaid) | Keys, auth zones, TLS and the isolated render network. |
| [Deployment profiles](#deployment-profiles) | [`10_deployment_infrastructure.mermaid`](diagrams/10_deployment_infrastructure.mermaid) | The base Compose file and its overlays. |

## System context

Who uses theStudio and which outside services it calls.

```mermaid
flowchart TB
    Creator["Creator / operator\n(console or desktop app)"]
    APIClient["API client\n(scripts, tools)"]
    IdP["OIDC identity provider\n(optional)"]

    subgraph Studio["theStudio (system boundary, runs locally in Docker)"]
        Console["Console\nNext.js :3200"]
        GW["API gateway\nFastAPI :8200"]
        Orch["Orchestrator\nstudio roles, spend, operations :8201"]
        Render["Render worker\nFFmpeg, render-net only"]
        Data["Data plane\nPostgreSQL, Redis, object store"]
    end

    subgraph Cloud["Cloud model APIs (your keys)"]
        TextLLM["Text models\nGemini, OpenAI, Anthropic"]
        Google["Google media\nOmni, Nano Banana, Gemini TTS, Lyria"]
        XAI["xAI\nGrok Imagine (optional)"]
        BytePlus["BytePlus\nSeedance (optional)"]
        Eleven["ElevenLabs\nsound effects (optional)"]
    end

    Platforms["Video platforms\nTikTok, YouTube, Instagram, Facebook\n(manual upload)"]

    Creator --> Console
    APIClient --> GW
    Console <-->|REST + SSE| GW
    GW -.->|validates tokens| IdP
    GW <-->|internal API| Orch
    Orch <--> Data
    Orch -->|render jobs| Render
    Orch -->|writing, review, QC| TextLLM
    Orch -->|shots, frames, voice, music| Google
    Orch -->|alternate video model| XAI
    Orch -->|alternate video model| BytePlus
    Orch -->|effects| Eleven
    Creator -.->|uploads approved masters| Platforms
```

## Containers

The services in the `thestudio` Compose project and their networks. The installed app opens only
3200 and 8200; the other host ports come from `docker-compose.ports.yaml` (`make up`).

```mermaid
flowchart LR
    subgraph Host["Docker Compose project: thestudio"]
        subgraph App["hgr-network"]
            Console["mission-control\n(console) :3200"]
            GW["api-gateway :8200"]
            Orch["orchestrator :8201"]
            Bus["protocol-bus-mcp :8202"]
            Dash["dashboard :8280"]
            PG["postgres :5533"]
            PGB["pgbouncer"]
            Redis["redis (TLS) :6480"]
            S3["object-store\nSeaweedFS :9100"]
            Jaeger["jaeger :16786"]
        end
        subgraph RenderNet["render-net (internal: no route out)"]
            Render["render-worker\nFFmpeg + C2PA"]
        end
    end

    Console -->|/api/gateway proxy| GW
    GW -->|/internal/*| Orch
    GW -->|state stream| Redis
    Orch --> PGB --> PG
    Orch --> Redis
    Orch --> S3
    Orch -->|render jobs| Render
    Orch <--> Bus
    Bus --> Redis
    Dash --> GW
    Orch -.->|OTLP| Jaeger
    GW -.->|OTLP| Jaeger
```

## Orchestrator components

Routes, studio services, the pure domain layer, storage and background tasks.

```mermaid
flowchart TB
    subgraph Orchestrator["orchestrator (services/orchestrator/orchestrator)"]
        Routes["routes/\nproductions.py, operations.py, internal.py"]
        subgraph Services["studio services"]
            Intake["studio_intake\nProducer, rights, lock"]
            Writing["studio_writing\nscript, review"]
            Shoot["studio_shoot\nreferences, shots"]
            Gen["studio_generation\none paid call, prompt screen"]
            QC["studio_qc\nQC, redos, production run"]
            Sound["studio_narration, studio_sound"]
            RenderSvc["studio_render\nrender, review, acts"]
            Other["studio_package, studio_storage,\nstudio_benchmark"]
            ByHand["studio_plan, studio_timeline,\nstudio_repair, studio_own_pictures,\nstudio_translate, studio_publishing\nwhat a person changes or asks for"]
        end
        subgraph Domain["studio/ (pure rules)"]
            Rules["roster, brief, producer, rights, cost,\nscript, shots, shoot, routing, qc,\nedit, episode, feature, bible,\nprovenance, platform_specs, workload"]
            Providers["providers/\nGemini, xAI, BytePlus, ElevenLabs"]
        end
        LLM["llm_delegation\ntext model routing"]
        Storage["storage_productions, storage_spend,\nstorage_benchmark, storage_agents\n(on storage_core)"]
        Heart["heartbeat_service\nagent heartbeats"]
        Consumer["protocol_bus_consumer"]
    end

    Routes --> Intake & Writing & QC & RenderSvc & Other & ByHand
    ByHand --> Gen
    QC --> Shoot --> Gen --> Providers
    QC --> Sound --> Gen
    QC --> RenderSvc
    Intake & Writing & QC --> LLM
    Services --> Rules
    Services --> Storage
    Heart --> Rules
```

## API gateway components

Auth, rate limits, screening, routers and the live stream.

```mermaid
flowchart TB
    Client["Console or API client"]
    subgraph Gateway["api-gateway (services/api-gateway/api_gateway)"]
        MW["middleware.py\nrequest ids, security headers, CORS"]
        Auth["auth\nAUTH_MODE: api_key | hybrid | oidc"]
        Rate["rate limits\nper-minute read and write limits"]
        Prod["routers/productions.py\n/v1/productions*, /v1/studio/*"]
        Ops["routers/operations.py\n/v1/operations/*"]
        Sys["routers/system.py\nhealth, readyz, metrics, maintenance"]
        SSE["/v1/stream/state\nserver-sent events"]
    end
    Orch["orchestrator /internal/*"]
    Redis["Redis state stream"]

    Client --> MW --> Auth --> Rate
    Rate --> Prod & Ops & Sys & SSE
    Prod -->|INTERNAL_SERVICE_API_KEY| Orch
    Ops --> Orch
    SSE --> Redis
```

## Protocol bus

Lanes, validation and the Redis streams behind them.

```mermaid
flowchart LR
    Producer["Publishers\n(orchestrator, agents)"]
    subgraph Bus["protocol-bus-mcp (services/protocol-bus-mcp)"]
        API["HTTP API :8090\nMCP_API_KEY"]
        Validate["Envelope and payload validation\nlanes: alpha, beta, delta, sigma, omega, rho"]
        Guard["Replay protection, dedup,\nTTL, back pressure"]
    end
    Streams["Redis streams\nprotocol:{lane}:{agent_id}\nprotocol:{lane}:broadcast"]
    Consumer["orchestrator\nprotocol_bus_consumer"]

    Producer --> API --> Validate --> Guard --> Streams
    Streams --> Consumer
```

## Production sequence

A production from idea to delivery, with the person's decisions.

```mermaid
sequenceDiagram
    actor User
    participant Console
    participant Gateway as API gateway
    participant Orch as Orchestrator
    participant LLM as Text model
    participant Media as Media providers
    participant Render as Render worker
    participant DB as PostgreSQL / object store

    User->>Console: New production, idea
    Console->>Gateway: POST /v1/productions, /producer
    Gateway->>Orch: /internal/productions/{id}/producer
    Orch->>LLM: Producer turn
    Orch->>DB: brief (draft)
    User->>Console: Run rights check, lock brief and cap
    Console->>Gateway: POST /rights-review, /lock-brief
    Orch->>LLM: Legal reviews the brief
    Orch->>DB: brief_locked, estimate, cap
    User->>Console: Write script and storyboard
    Orch->>LLM: Head Writer, Script Editor, Legal
    Orch->>LLM: Flow Master plans how shots join
    Orch->>DB: scenes, shots, shot-list estimate
    opt draw the comic
        User->>Console: Draw the comic
        Orch->>LLM: Storyboard Artist plans the panels
        Orch->>Media: comic pages
    end
    opt estimate over the cap
        User->>Console: Approve estimate
    end
    opt change shots, own pictures
        User->>Console: Edit the storyboard
        Orch->>LLM: Legal reads the change
        Orch->>DB: shots, new estimate
    end
    User->>Console: Start filming
    Console->>Gateway: POST /produce
    loop each shot (in waves)
        Orch->>DB: reserve spend
        Orch->>LLM: Legal reads the prompt
        Orch->>Media: generate take
        Orch->>DB: take, asset, settle spend
    end
    Orch->>LLM: Creative QC watches the clips, redos
    Orch->>LLM: Flow Master looks at every cut
    Orch->>LLM: Sound Effects watches the clips
    Orch->>Media: narration, effects, score
    Orch->>Render: render masters
    Render-->>Orch: masters with captions, tag, C2PA
    Orch->>DB: in_review
    opt own cut
        User->>Console: Edit the timeline
        Orch->>Render: render the new cut
    end
    User->>Console: Screening: approve or send back
    Console->>Gateway: POST /review
    Orch->>DB: delivered
```

## Studio roster

The 38 roles: Producer, Director, four departments with a head and a reviewer, and the support ring.

```mermaid
flowchart TB
    User["You"]
    P["STUDIO-01-PRODUCER\nProducer"]
    D["STUDIO-02-DIRECTOR\nDirector"]

    subgraph Story["Story"]
        S3["STUDIO-03-HEAD-WRITER\nhead"]
        S4["STUDIO-04-SCRIPT-EDITOR\nreviewer"]
        S5["STUDIO-05-SCREENWRITER"]
        S6["STUDIO-06-DIALOGUE"]
        S7["STUDIO-07-HOOK-WRITER"]
        S8["STUDIO-08-RESEARCHER"]
    end
    subgraph Art["Art and Look"]
        A9["STUDIO-09-PRODUCTION-DESIGNER\nhead"]
        A10["STUDIO-10-ART-REVIEWER\nreviewer"]
        A11["STUDIO-11-CHARACTER-DESIGNER"]
        A12["STUDIO-12-ENVIRONMENT-DESIGNER"]
        A13["STUDIO-13-STORYBOARD"]
    end
    subgraph Camera["Camera and Shots"]
        C14["STUDIO-14-DP\nhead"]
        C15["STUDIO-15-CONTINUITY\nFlow Master"]
        C16["STUDIO-16-SHOT-PHOTOREAL"]
        C17["STUDIO-17-SHOT-STYLIZED"]
        C18["STUDIO-18-SHOT-ANIMATION"]
        C19["STUDIO-19-PERFORMANCE"]
        C20["STUDIO-20-VFX"]
    end
    subgraph Post["Sound and Post"]
        P21["STUDIO-21-POST-SUPERVISOR\nhead"]
        P22["STUDIO-22-MIX-REVIEWER\nreviewer"]
        P23["STUDIO-23-VOICE"]
        P24["STUDIO-24-COMPOSER"]
        P25["STUDIO-25-SOUND-EFFECTS"]
        P26["STUDIO-26-EDITOR"]
        P27["STUDIO-27-COLORIST"]
        P28["STUDIO-28-TITLES"]
    end
    subgraph Ring["Support ring"]
        R29["STUDIO-29-LINE-PRODUCER"]
        R30["STUDIO-30-LEGAL"]
        R31["STUDIO-31-SAFETY"]
        R32["STUDIO-32-ARCHIVIST"]
        R33["STUDIO-33-VERSION-KEEPER"]
        R34["STUDIO-34-RENDER-WRANGLER"]
        R35["STUDIO-35-TECHNICAL-QC"]
        R36["STUDIO-36-CREATIVE-QC"]
        R37["STUDIO-37-PACKAGER"]
        R38["STUDIO-38-AUDIENCE"]
    end

    User <--> P
    P --> D
    D --> S3 & A9 & C14 & P21
    S3 --> S5 & S6 & S7 & S8
    S4 -.->|reviews| S3
    A9 --> A11 & A12 & A13
    A10 -.->|reviews| A9
    C14 --> C16 & C17 & C18 & C19 & C20
    C15 -.->|reviews| C14
    P21 --> P23 & P24 & P25 & P26 & P27 & P28
    P22 -.->|reviews| P21
    Ring -.->|cost, rights, safety, QC, packaging| D
```

## Data plane

What the orchestrator stores where.

```mermaid
flowchart LR
    Orch["orchestrator"]
    subgraph PG["PostgreSQL (ulr)"]
        Prod["productions\nproduction_scenes\nproduction_shots\nproduction_takes\nproduction_assets"]
        Spend["studio_spend_reservations"]
        Bench["studio_benchmark_runs"]
        Agents["agent heartbeats\nagent action events\nLLM cost ledger"]
    end
    S3["Object store\nreferences, takes, audio,\ncaptions, masters, thumbnails"]
    Redis["Redis\nstate stream, protocol streams, locks"]
    Render["render worker"]

    Orch -->|rows, row locks| Prod
    Orch -->|reserve, settle, release| Spend
    Orch --> Bench
    Orch --> Agents
    Orch -->|put media| S3
    Orch -->|heartbeats, events| Redis
    S3 -->|inputs| Render
    Render -->|masters| Orch
```

## Security and trust boundaries

Keys, auth zones, TLS and the isolated render network.

```mermaid
flowchart TB
    subgraph Desktop["User machine"]
        Browser["Console in the browser\nor desktop app"]
        Vault["Console vault\nAES-256-GCM, MISSION_CONTROL_ADMIN_KEY"]
    end
    subgraph Edge["Gateway boundary"]
        GW["api-gateway\nAPI key / OIDC roles, rate limits"]
    end
    subgraph Core["Service boundary (internal service key)"]
        Orch["orchestrator\nrights screen on brief, script, new words in a prompt, finished film;\nPII redaction and safety checks on text model calls"]
        Bus["protocol-bus-mcp\nMCP_API_KEY"]
    end
    subgraph Isolated["render-net (no route out)"]
        Render["render-worker\nRENDER_WORKER_API_KEY"]
    end
    subgraph DataTLS["Data plane (TLS)"]
        PG["PostgreSQL verify-full"]
        Redis["Redis rediss://"]
    end
    Cloud["Provider APIs\nkeys per request, never stored"]

    Browser --> Vault
    Browser -->|keys in the request vault| GW
    GW -->|INTERNAL_SERVICE_API_KEY| Orch
    Orch --> Bus
    Orch -->|job inputs only| Render
    Orch --> PG
    Orch --> Redis
    Orch -->|HTTPS| Cloud
```

## Deployment profiles

The base Compose file and its overlays.

```mermaid
flowchart TB
    Base["deploy/docker-compose.yaml\nproject: thestudio"]
    Dev["docker-compose.dev.yaml\nlocal development"]
    Staging["docker-compose.staging.yaml"]
    ProdO["docker-compose.prod.yaml"]
    Installer["docker-compose.installer.yaml\npublished thestudio-* images\nproject: thestudio-app (desktop app)"]
    Mon["docker-compose.monitoring.yaml\nPrometheus, Alertmanager, Grafana,\nLoki, Promtail"]

    Base --> Dev
    Base --> Staging
    Base --> ProdO
    Base --> Installer
    Mon -.->|joins thestudio_hgr-network| Base
    Electron["theStudio Console\n(Electron, NSIS installer)"] -->|docker compose up| Installer
```

## Maintenance

Update the `.mermaid` file and the block on this page together when services, ports,
networks, the roster or the production flow change. See [DIAGRAM_STANDARDS.md](DIAGRAM_STANDARDS.md).
