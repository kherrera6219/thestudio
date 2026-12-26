# theStudio — Error Codes

Document number: TS-3.05
Document version: 2.5
Last updated: 2026-12-26
Status: Canonical
Audience: Developers, operators, and support

Every error answer of the gateway and the orchestrator has the same form. `detail` is as it
always was, and `error` says the same for a program and a person:

```json
{
  "detail": "a shoot is already running on this production",
  "error": {
    "code": "production_busy",
    "message": "A shoot is already running on this production",
    "next_step": "Wait until that work is done, or stop it first.",
    "request_id": "5f0c6d1e8b7a4c0f9d2e3b4a5c6d7e8f"
  }
}
```

- `code` is stable: look at this one in a program, never at the words. New codes may come, so
  treat one you do not know by its HTTP status.
- `message` and `next_step` are for the person. The words may change.
- `request_id` is also the `X-Correlation-Id` header. The gateway's log line of the request,
  the orchestrator's log and the activity log have the same id. A client may send its own as
  `X-Request-Id` (letters, digits, `.`, `_`, `:` and `-`).
- An answer 429, and a 503 that clears by itself, says in `Retry-After` how many seconds to wait.
- On the live stream the event `stream_error` has the same two fields as its data.

## Codes

The list is `CODES` in `shared_runtime/api_errors.py`. `python scripts/generate_error_codes.py`
writes it here, and a test fails when this page is behind. The message is what is said when the
error brings no words of its own.

<!-- error-codes:start -->

| Code | HTTP | Message | Next step |
|---|---|---|---|
| `bad_request` | 400 | The request can't be used as it is. | Correct what the message names and try again. |
| `text_not_storable` | 400 | The text has a character that can't be saved. | Remove the character, often a broken emoji, and try again. |
| `invalid_request` | 422 | A field is missing or not valid. | Correct the fields that are named and try again. |
| `request_too_large` | 413 | This request is too large. | Send less at once: shorten the text or split it. |
| `range_past_the_end` | 416 | The file ends before the part that was asked for. | Ask for a part inside the size in the Content-Range header. |
| `route_not_found` | 404 | The studio has no such address. | Check the address. After an update, reload the console. |
| `method_not_allowed` | 405 | This address can't be used in this way. | Check the method (GET, POST or DELETE) in the API description. |
| `key_missing` | 401 | This needs a key, and the request had none. | Unlock the console again, or send a key in the X-API-Key header. |
| `key_invalid` | 401 | The key or sign-in is not one the studio knows. | Check the key. If keys were just changed, restart the studio and unlock the console. |
| `sign_in_expired` | 401 | Your sign-in has expired. | Sign in again. |
| `role_missing` | 403 | This key may not do that. | Use a key with the right role: read, mutate or admin. |
| `rate_limited` | 429 | Too many requests in a short time. | Wait until the number of seconds in the Retry-After header has passed, then try again. |
| `not_found` | 404 | That could not be found. | Check the id, or go back to the list and open it again. |
| `production_deleted` | 410 | This production was deleted. | Look in Productions, Trash: there it can be put back until its days are over. |
| `not_possible_now` | 409 | That is not possible at this point. | Do what the message names first, or reload the page to see where the production is. |
| `production_busy` | 409 | The studio is already working on this. | Wait until that work is done, or stop it first. |
| `stopped` | 409 | It was stopped, as you asked. | Start it again when you are ready. |
| `brief_not_ready` | 409 | The brief is not ready to lock. | Settle the points that are listed, then lock it. |
| `spend_cap_reached` | 409 | This would pass a spending cap. | Raise the cap that the message names, or make the film shorter. |
| `rights_blocked` | 409 | Legal stopped this because of someone else's rights. | Take the real person, character, brand or lyric out of the shot and try again. |
| `prompt_refused` | 422 | The provider refused the prompt, and a reworded one too. | Rewrite the shot yourself, or leave it out. |
| `unexpected` | 500 | Something went wrong inside the studio. | Try again in a minute. If it keeps happening, make a diagnostic report under Settings. |
| `service_failed` | 502 | A part of the studio did not do its work. | Try again in a minute. If it keeps happening, make a diagnostic report under Settings. |
| `studio_unreachable` | 502 | The studio's main service is not answering. | Wait a minute while it starts. If it stays away, restart theStudio. |
| `internal_key_rejected` | 502 | The studio's own services do not accept each other's key. | Restart theStudio, so that all of it reads the same INTERNAL_SERVICE_API_KEY. |
| `provider_failed` | 502 | The provider did not deliver. | Try the step again. What was already made is kept. |
| `render_failed` | 502 | The film could not be put together. | Try the step again. The clips are kept. |
| `service_unavailable` | 503 | A part of the studio is not available now. | Try again in a minute. If it keeps happening, make a diagnostic report under Settings. |
| `provider_not_set_up` | 503 | No provider is set up for this. | Add the provider's key under Settings, then try again. |
| `database_unavailable` | 503 | The studio's database is not answering. | Check whether your last change is there, then try again shortly. |
| `media_store_unavailable` | 503 | The studio's media store is not answering. | Try again in a minute. If it keeps happening, make a diagnostic report under Settings. |
| `render_worker_unavailable` | 503 | The render worker is not answering. | Try again in a minute. If it keeps happening, make a diagnostic report under Settings. |
| `shutting_down` | 503 | The studio is shutting down. | Start the step again when the studio is back. |
| `not_ready` | 503 | The studio is not ready yet. | Wait a minute while its services start, then try again. |
| `live_updates_unavailable` | 503 | Live updates are not available now. | Reload the page to see the newest state. They come back by themselves. |
| `gateway_not_configured` | 503 | The gateway's settings are not complete. | Check INTERNAL_SERVICE_API_KEY and the sign-in settings, then restart theStudio. |
| `still_working` | 504 | This step is taking longer than the console waits. | Reload the page in a few minutes, before you start the step again. |

<!-- error-codes:end -->

To add a code: put it in `CODES`, then give it to the error with `ApiProblem(status, detail,
code="…")` in a route, or with `api_code = "…"` on the studio's own exception class. A code
belongs to one HTTP status. Never change what a code means and never use an old one again.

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
| 409 | The first request with this `Idempotency-Key` still runs (with `Retry-After`), or it broke off after money may have been spent | text | Ask again with the same key; without `Retry-After`, look at the production first |
| 422 | The `Idempotency-Key` was used for another request | text | Use a new key for a new action |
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
