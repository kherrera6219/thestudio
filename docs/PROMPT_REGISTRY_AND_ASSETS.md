# Prompt Registry and Prompt Assets

Document number: TS-4.06
Document version: 2.3
Last updated: 2026-12-23
Status: Canonical
Audience: Developers

**Where studio prompts live.** theStudio's prompts are built in code, next to the logic
that parses the answers: `studio/producer.py` (Producer chat), `studio/direction.py`
(creative plan, research), `studio/art.py` and `studio/final_review.py` (reviews), `studio/script.py`,
`studio/episode.py` and `studio/feature.py` (scripts and outlines), `studio/shoot.py` and
`studio_shoot.py` (shot prompts), `studio/qc.py` and `studio_qc.py` (Creative QC),
`studio/narration.py`, `studio_package.py` (thumbnail) and `studio/rights.py` (rights
checks). The persona system prompts come from `studio/personas.py`, and the lines that change with the
kind of production from `studio/project_guidance.py`, which includes the role's sections of the
core playbook in `knowledge/film/`. `studio_context.py` puts the production's status sheet and
up to three how-to guides ahead of the task.

**What the registry holds.** Nothing today. theFactory's twelve asset files were removed,
and the loader treats a missing `prompt_assets/` directory as normal. The mechanism stays:
moving the studio prompts into it, with the integrity manifest, is the way to get versioned,
tamper-evident studio prompts. The production audit (`AI-001`) checks that the studio role
instructions exist and that any asset file is pinned in the manifest.

## Real Design

`services/orchestrator/orchestrator/prompt_registry.py` is a lightweight in-memory registry, not a class:

```python
@dataclass(frozen=True)
class PromptAsset:
    prompt_id: str
    version: str
    owner_agent_id: str
    template: str
    variables: tuple[str, ...]
    change_note: str
    created_at: str
    sha256: str = field(init=False)  # computed in __post_init__

    def render(self, **kwargs: Any) -> str: ...   # raises ValueError on missing variables
    def to_record(self) -> dict[str, Any]: ...

def register(asset: PromptAsset) -> None: ...
def get(prompt_id: str) -> PromptAsset: ...       # raises KeyError if not registered
def list_prompts() -> list[dict[str, Any]]: ...
def load_prompt_assets(directory: Path | None = None) -> int: ...
```

`load_prompt_assets()` runs once at orchestrator startup, reading every `*.json` file (except `manifest.json`) from `prompt_assets/` and registering it. There is no `PromptNotFoundError` — `get()` raises a plain `KeyError`.

## Asset Files

Prompt assets are flat JSON files under `services/orchestrator/orchestrator/prompt_assets/`, named `{prompt_id}.v{N}.json` (for example `shot_prompt.v1.json`) — no subdirectory taxonomy, no `.txt` extension. Each file's JSON shape maps directly to `PromptAsset`'s fields: `prompt_id`, `version`, `owner_agent_id`, `template`, `variables`, `change_note`, `created_at`.

## Integrity Manifest (SHA-256 Fingerprinting)

An optional `prompt_assets/manifest.json` maps `{prompt_id: expected_sha256}`. When present:
- Each loaded asset's computed SHA-256 (over its template text) is compared against the manifest entry.
- A mismatch is **fail-closed** — the asset is rejected (not registered) and a `SECURITY:` error is logged, not silently accepted.
- `PROMPT_INTEGRITY_ENFORCED=true` additionally requires every asset to *have* a manifest entry — an asset with no manifest record is rejected too under strict mode.
- With no manifest file present at all, loading behaves exactly as it did before the manifest feature existed (no integrity checks, full backward compatibility).

This is the real audit-traceability mechanism this document previously omitted: every model call that renders a registered prompt can attach `PromptAsset.sha256`/`version`/`prompt_id` to the chain trace, giving a tamper-evident record of exactly which prompt template produced a given LLM call.

## Adding a New Prompt

1. Create `prompt_assets/{prompt_id}.v1.json` with `prompt_id`, `template`, `variables`, `owner_agent_id`, `change_note`, `created_at`.
2. If an integrity manifest is in use, add the new asset's SHA-256 to `prompt_assets/manifest.json` (compute it the same way `PromptAsset.__post_init__` does: SHA-256 of the raw template string).
3. Reference the asset by `prompt_id` via `prompt_registry.get(prompt_id).render(**variables)` from the studio module that needs it.
