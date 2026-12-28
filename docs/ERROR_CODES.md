# theStudio — Error Codes

Document number: TS-3.05
Document version: 2.4
Last updated: 2026-12-26
Status: Canonical
Audience: Developers, operators, and support

theStudio reports errors in two ways: plain HTTP errors from the production routes, which
is what the console and API clients see today, and the structured `FactoryError` codes
from `shared_runtime/errors.py`, which the orchestrator renders if one is raised but which
no studio code raises yet.

## Production route errors

| HTTP | Raised by | Body | What to do |
|---|---|---|---|
| 400 | `ProductionError` on create or brief update, bad status filter, bad id | text | Fix the request |
| 401 / 403 | Gateway auth | text | Use a key with `read` (GET) or `mutate` (POST) |
| 404 | Unknown production, shot, act or take (`LookupError`) | text | Check the id |
| 410 | The production is in the trash or was deleted for good | text | In the trash: Productions, Trash, Undo |
| 409 | Moving a production to the trash while the studio works on it | text | Stop it first |
| 409 | `ProductionError` on a step that the production's status doesn't allow (for example a script before the brief locks, a shoot before an over-cap estimate is approved) | text | Do the earlier step first |
| 409 | `SpendRefused` | `{"status": "over_cap", "scope": "production" \| "monthly", "message": …}` | Raise the production's cap or `STUDIO_MONTHLY_CAP_USD` |
| 409 | `GenerationBlocked` (rights check refused the prompt) | `{"status": "rights_blocked", "rights_review": …}` | Change the shot so it names no real person, character, brand or lyric |
| 409 | `/stop` while nothing runs on the production | text | Nothing to do |
| 409 | A person stopped the step while its request was open (`job_stop.StopRequested`), such as writing the script | "stopped, as you asked; …" | Start it again when you are ready |
| 422 | `GenerationEscalated` (provider refused the prompt and its rewrite) | `{"status": "escalated", "refusals": […], "prompts": […]}` | Rewrite the shot yourself or drop it |
| 502 | `ProviderError` from a media provider, `RenderFailed` from the render worker | text | Check the provider or render worker log; run the step again |
| 503 | `StorageUnavailable` (object store), `RenderUnavailable` (render worker down), or no provider key | text | Check `/health`, start the missing service or add the key in the vault |
| 503 | The orchestrator is shutting down | text | Start the step again when it is back |

Running `/produce` again after a 502 or 503 is safe: finished shots and passes are
skipped. It may cost money again: a paid call is free only when it was never sent or the
provider clearly turned it down (`ProviderNotCharged`: a 4xx, a rate limit, no connection).
Any other failure after sending counts at its estimate, or at its price when that is known
(`ProviderCharged`).

## Render worker errors

The render worker (internal only) answers 401 without its key, 413 when inputs exceed
`RENDER_MAX_INPUT_BYTES`, 422 for a bad timeline (`SpecError`), missing or non-media
inputs, 409 for a render that was cancelled, 503 when FFmpeg is missing, and 503 with
`Retry-After` when too many renders wait (the orchestrator asks again). The orchestrator turns these into `RenderFailed`
or `RenderUnavailable`.

## Structured error codes

**Standard:** Local-First Error Handling Standard §7 — `FACTORY-<CATEGORY>-<NNN>`.
**Source of truth for categories/severities:** `shared_runtime/errors.py`
(`ErrorCategory`, `ErrorSeverity`, `make_error_code`).

Codes are stable and searchable. When you add a new code, append it here and use the next
free number within its category. Never renumber an existing code.

## Severity levels (§3)
`Info` · `Warning` · `RecoverableError` · `CriticalError` · `FatalError`

## Categories (§2) and allocated codes

| Code | Severity | When raised | User message / recovery |
|---|---|---|---|
| `FACTORY-UNEXPECTED-001` | Critical | Catch-all wrap at an application boundary (`wrap_unexpected`) | "An unexpected error occurred." / Try again; generate diagnostics |
| `FACTORY-VALIDATION-001` | Recoverable | Request/payload fails validation | "The request was not valid." / Correct the input and retry |
| `FACTORY-STORAGE-001` | Recoverable | Object/blob store read/write failure | "Storage is temporarily unavailable." / Try again shortly |
| `FACTORY-DATABASE-001` | Critical | DB transaction failed / rolled back | "A data operation could not be completed." / Try again |
| `FACTORY-INTEGRITY-001` | Critical | SHA-256 digest mismatch on load/import | "A file failed its integrity check." / Restore a trusted backup |
| `FACTORY-SIGNATURE-001` | Critical | ECDSA signature missing/invalid on import | "A file's signature could not be verified." / Import a verified copy |
| `FACTORY-ENCRYPTION-001` | Critical | Decryption failed for current identity | "This data could not be decrypted." / Use the account that created it |
| `FACTORY-GENERATION-001` | Recoverable | Empty/malformed generated output | "Generation did not produce a valid result." / Run the step again |
| `FACTORY-PLUGIN_EXECUTION-001` | Recoverable | Sandboxed code execution failed/timed out | "A generated step could not run." / Retry or adjust the request |
| `FACTORY-IMPORT_EXPORT-001` | Recoverable | Import/export validation failed | "The file could not be imported/exported." / Check the file and retry |
| `FACTORY-PERMISSION-001` | Recoverable | Operation not permitted for caller | "You do not have permission for this action." / Check access and retry |
| `FACTORY-FILESYSTEM-001` | Recoverable | Atomic write / file op failed | "A file could not be saved." / Free up space or retry |
| `FACTORY-CONFIGURATION-001` | Critical | Required configuration missing/invalid | "The application is not configured correctly." / Check settings |
| `FACTORY-MODEL_EXECUTION-001` | Recoverable | LLM/model call failed | "An AI step could not complete." / Run the step again |

> Numbers are allocated per category. The `001` rows above are the seed allocations; add
> `002`, `003`, … within a category as new distinct conditions are introduced.

## Usage

```python
from shared_runtime.errors import FactoryError, ErrorCategory, ErrorSeverity

raise FactoryError(
    category=ErrorCategory.INTEGRITY,
    code_number=1,                      # → FACTORY-INTEGRITY-001
    component="ArtifactStore",
    operation="LoadArtifact",
    user_message="A file failed its integrity check.",
    developer_message="sha256 mismatch: expected … got …",   # sanitised, no secrets
    recovery_action="Restore a trusted backup or import a verified copy.",
    severity=ErrorSeverity.CRITICAL,
)
```

At an API/UI boundary, send `err.to_user_payload()` (secret-free) and log `err.to_dict()`.
