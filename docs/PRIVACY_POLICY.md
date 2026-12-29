# Privacy Policy — theStudio

Document number: TS-8.01
Document version: 2.10
Last updated: 2026-12-29
Status: Draft; legal review required
Audience: Operators, maintainers, legal reviewers, and compliance reviewers

## 1. Overview

theStudio is self-hosted software that turns a person's idea into an AI-generated video.
This policy describes what data theStudio stores and where it sends it. It applies to
operators running theStudio, contributors to the codebase, and anyone integrating with its
API. theStudio has no hosted service of its own: the operator runs it and is the data
controller.

## 2. Data stored

The console shows the same list in **Settings → Your data**. Both come from
`apps/mission-control/app/lib/data-care.json`, and a test compares it with the providers in
the code (`tests/services/test_data_care.py`).

| Data | Where | How to remove it |
|---|---|---|
| Your productions: ideas, talks with the Producer, scripts, shots, notes and approvals | The studio's database on this PC | Open the production and choose Move to trash. It is removed for good after its time there (30 days unless you changed it), or at once with Delete for good in Productions, Trash |
| Pictures, clips, voices, music and finished films | The studio's media store on this PC | They go with their production. A picture that another production uses stays until that one is deleted too |
| What was spent, and who approved what | The studio's database on this PC | Kept when a production is deleted, with its title, so that your books and the monthly cap stay right. It holds no scripts or pictures. It goes when you uninstall theStudio and choose Remove everything |
| Your provider keys | An encrypted vault on this PC | Settings, API keys: Configure, then Clear |
| Backups of the studio | The backup folder on this PC, named in Settings, Backups | Delete the backup's folder. A backup still holds productions that you deleted after it was made; restoring it does not bring back those you deleted for good |
| Copies you saved: exports and videos | The folder you chose | Delete the files yourself; the studio does not know where they are |
| Technical logs of the services and of the crew's signs of life | Docker and the studio's database on this PC | Databases: Delete old event records. Docker replaces its own logs over time |

In technical terms: the database is PostgreSQL, the media store is SeaweedFS, crew status and
live messages also pass through Redis, keys are encrypted with AES-256-GCM (or kept in
HashiCorp Vault when that is configured), and service logs are in Docker, plus Loki and Jaeger
when they are switched on. The desktop app keeps up to 50 MB of its own logs in its folder, with
keys, passwords, email addresses and the Windows user name masked.

theStudio's content rules forbid real people and real footage, so a brief should not hold
personal data about anyone else. Operators remain responsible for what users type.

## 3. Data sent to third parties

theStudio calls the AI providers whose keys the operator adds:

| Provider | Used for | What it gets | How long it keeps that |
|---|---|---|---|
| Google Gemini | Writing and reviews, web research, and by default pictures, video, voices and music | Your idea and talks with the Producer, the script, shot descriptions, reference pictures, the clips, drafts and finished film with their sound for review, and the words to speak or search for | Google keeps what it gets, and its answers, for 55 days to look for misuse, also when the studio asks it not to store them or deletes a video request ([terms](https://ai.google.dev/gemini-api/terms)) |
| OpenAI | Writing and reviews, only when you choose it as a language model | Your idea and talks with the Producer, the script, shot descriptions, and pictures and frames of the film for review | As long as its own terms say ([terms](https://openai.com/policies/)) |
| Anthropic | Writing and reviews, only when you choose it as a language model | Your idea and talks with the Producer, the script, shot descriptions, and pictures and frames of the film for review | As long as its own terms say ([terms](https://www.anthropic.com/legal)) |
| xAI (Grok Imagine) | Video, only when you add its key | Shot descriptions and reference pictures | As long as its own terms say ([terms](https://x.ai/legal/terms-of-service-enterprise)) |
| BytePlus (Seedance) | Video, only when you add its key | Shot descriptions and reference pictures | As long as its own terms say ([terms](https://docs.byteplus.com/en/docs/ModelArk/Specific_Terms_for_the_BytePlus_Video_Generation_Model_Services)) |
| ElevenLabs | Sound effects, only when you add its key | Descriptions of the sounds | As long as its own terms say ([terms](https://elevenlabs.io/sound-effects-terms)) |
| Ollama | Writing and reviews, only when you set it up as a language model on your own computer | The same as to the other language models, but to the address you set, which is this PC unless you change it | Whatever you set up there |

To stop sending anything to a provider, clear its key in Settings, API keys. What a provider already has can't be taken back from here: ask it, or delete it in your account there. Deleting a production in the studio does not reach the providers.

Requests to Google for pictures, voices and music ask it not to store them (`store: false`).
A video request has to be stored (`store: true`), or Google does not hand the clip out. It
holds the shot description and the reference pictures. The studio deletes it as soon as the
clip is here; when that fails, or the clip never came, Google keeps it for the time set in
your Google AI Studio account (55 days unless you change it, 1 day on the free tier). Its
[usage policy](https://ai.google.dev/gemini-api/docs/usage-policies) keeps the 55 days anyway.
Changing a clip, whether you ask for it or the studio repairs a rejected one, sends the clip itself to
Google's file store. The studio deletes it there
after the order; when that fails, Google drops it after two days.
The desktop app's first setup says what the providers it asks for get.

Before any text prompt leaves, PII-shaped strings (emails, phone numbers, card numbers,
keys and similar) are redacted and secret patterns are scanned
([LLM_SAFETY_AND_DOCUMENT_PARSER.md](LLM_SAFETY_AND_DOCUMENT_PARSER.md)). Media prompts are
checked for rights issues but not redacted. Each provider's own terms, retention and
data-processing commitments apply; the operator must accept them.

The support file (**Settings → Support file**) is saved on this PC and sent nowhere. It holds no
keys, titles, scripts, prompts, names or email addresses.

Once a day the desktop app reads one public file on GitHub to see whether there is a new version.
The request says nothing about you, the PC or your productions; GitHub sees the internet address
it comes from. **Settings → Updates** switches it off.

Nothing else leaves the machine unless the operator configures it (for example a pager
webhook or an external log store).

## 4. Retention

| Data | Default | Control |
|---|---|---|
| Productions, their records and their media | Until deleted | **Move to trash** on the production, then **Delete for good**, or by itself after `STUDIO_TRASH_DAYS` (30) days in the trash |
| Unused media of a production that is kept | Until cleaned up | The production's clean-up (a preview by default; for finished films also by itself, when you switch that on); size limits in `studio/storage_policy.py` |
| That a production was deleted: its id and the date | Always | So that restoring an older backup does not bring it back |
| Spending, and the log of who approved what | Always, with the production's title | None: both are append-only |
| Old event records (crew status and actions) | 90 days | **Databases → Delete old event records**, `AUDIT_RETENTION_DAYS`, `make prune-audit` |
| Redis streams | Rolling window | `MAX_STREAM_LEN` |

## 5. Security

TLS between services and data stores, role-based API keys with no built-in defaults in
production, an encrypted vault, non-root containers, an isolated render network, and
prompt-injection screening on the Producer chat. See [../SECURITY.md](../SECURITY.md).

## 6. Generated content

Every master carries a provenance manifest, an embedded `ai_generated` tag and, when
signing is set up, a C2PA Content Credential. Operators should keep these when publishing
and use each platform's AI-content label.

## 7. Operator responsibilities

- Control access to the console, the API and the data volumes.
- Encrypt the disks that hold the volumes.
- Accept each AI provider's terms and data-processing agreement.
- Set and enforce retention and deletion; handle access and erasure requests (GDPR Art.
  15 and 17, CCPA).
- Report breaches as the law requires (GDPR Art. 33, CCPA §1798.82).

## 8. Contact

Use the channels in [../SECURITY.md](../SECURITY.md).
