# Kasper AI Telegram Bot

## Runtime configuration

Set these environment variables in the deployment platform (never commit secrets):

- `TELEGRAM_BOT_TOKEN` — required Telegram bot token.
- `OPENAI_API_KEY` — required OpenAI API key.
- `ADMIN_IDS` — optional comma-separated Telegram numeric user IDs. Legacy `ADMIN_ID` is accepted as a fallback.
- `CHAT_MODEL` — optional text model; default: `gpt-4o-mini`.
- `VISION_MODEL` — optional vision model; default: `gpt-4o`.
- `IMAGE_MODEL` — optional image model; default: `gpt-image-1`.
- `AGENT_WEB_SEARCH` — enable the Responses API web-search tool for `/agent`; defaults to `true`. The agent falls back to a non-web response if the tool is unavailable.
- `DATABASE_PATH` — optional SQLite file path; default: `memory.db`.
- `MAX_PDF_BYTES` — maximum uploaded PDF size; default: 15 MiB.
- `MAX_PDF_PAGES` — maximum total PDF pages; default: 80.
- `MAX_SCANNED_PDF_PAGES` — maximum scanned pages rasterized and sent to vision; default: 5.
- `MAX_PHOTO_BYTES` — maximum downloaded photo size; default: 10 MiB.
- `RATE_LIMIT_SECONDS` — per-user paid-request cooldown; default: 2 seconds.
- `MAX_CONCURRENT_PER_USER` — maximum simultaneous paid provider requests per user; default: 2.

## AI capabilities

- Text chat with per-user conversation history.
- Image understanding using the configured vision model.
- Text PDF extraction and summarization.
- Scanned PDF OCR/visual analysis for a bounded number of pages (requires Poppler).
- Image generation.
- Smart prompt modes: think, research, debate, translate, rewrite, SEO, and code.
- `/agent` task analysis with optional web search. Web search availability and model/account access must be verified with a live API test.

The scanned-PDF page cap is intentionally separate from the total PDF page cap to limit memory use and provider cost. If a document has more scanned pages than the cap, the response reports that only the first configured number of pages were processed.

## Local setup

Python 3.11 is supported.

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python main.py
```

Scanned/image-only PDFs require Poppler for `pdf2image`. Install Poppler in the runtime image and ensure its binaries are on PATH. Text-based PDFs do not require Poppler.

## Persistent storage on Railway

Mount a Railway Volume and set `DATABASE_PATH` to a file inside its mount directory, for example `/data/memory.db`. Without a persistent volume, local container storage may be lost on redeploy/restart. Do not change the production variable until the volume is attached and the migration/backup plan is ready.

## Safety notes

- API keys are read from environment variables.
- SQLite connections are opened per operation and closed reliably; WAL is enabled at database initialization.
- User-facing provider errors do not expose raw exception details.
- Admin callbacks are checked server-side against `ADMIN_IDS`.
- This repository's CI runs Python compilation and pytest; passing CI is not a live Telegram/OpenAI integration test.


## Credits, activation keys and subscriptions

The bot now has an internal prepaid-credit wallet:

- Each user has a non-negative integer credit balance.
- Every credit adjustment/spend is recorded in \`credit_ledger\` with a globally unique idempotency reference.
- Duplicate ledger references do not apply twice.
- Spending cannot make a balance negative.
- Failed provider calls trigger an automatic compensating credit entry.
- Service prices are configured in \`CREDIT_COSTS\` in \`main.py\` (initial defaults: chat 1, vision 2, PDF 2, image 10, agent 3, smart commands 1).
- \`/balance\` shows wallet balance and active subscriptions.
- \`/plans\` explains the activation-key plans.
- \`/redeem CODE\` redeems a single-use key.

Admin commands (numeric Telegram IDs must be configured in \`ADMIN_IDS\`):

- \`/key CREDITS DAYS [COUNT] [PLAN]\` creates up to 50 single-use keys. The plaintext is shown once; only its SHA-256 hash is stored.
- \`/credit USER_ID DELTA REASON\` adds or removes credits with a ledger record. Negative adjustments are rejected if they would make the balance negative.
- \`/broadcast MESSAGE\` sends a message to registered bot users and reports delivery failures.
- \`/admin\` opens statistics, users, activation-key status and broadcast guidance.

Activation keys may grant credits, a subscription duration, or both. Subscription duration is extended from the current expiry for an active subscription of the same plan. Keys are redeemed atomically and cannot be reused.

**Payment boundary:** this implementation is an internal wallet and manual activation-key system. It does not charge cards, accept online payments, or verify bank transfers. Do not sell a key as paid until an authorized payment workflow has been integrated and reconciled. Payment provider selection and webhook verification are a separate step.

**Operational caution:** back up the existing SQLite database before rolling out the new schema. The tables are created with \`CREATE TABLE IF NOT EXISTS\`; existing user and conversation records remain in place, but verify a backup and persistence volume before production cutover.


## Phase 5 — abuse protection and operational telemetry

- Paid provider requests are protected by a per-user cooldown (default 2 seconds) and a per-user concurrent-request ceiling (default 2).
- Configure `RATE_LIMIT_SECONDS` and `MAX_CONCURRENT_PER_USER` to tune those controls.
- Provider usage events store user ID, service label, charged credits, success/failure and latency. They do not store prompts, uploaded documents, image bytes, API keys or provider response content.
- Failed provider calls attempt an idempotent compensating credit refund; refund failures are logged at critical level for administrator follow-up.
- `/usage` and `/health` are administrator-only operational summaries.
- `/revoke_key CODE` revokes an activation key that has not yet been redeemed.

**Scope note:** request cooldown and concurrency state are in-memory and apply per running process. They reset on restart and are not shared across multiple Railway replicas. A distributed limiter is required before horizontal scaling. The in-memory guard is a best-effort abuse control, not a cross-replica security boundary.

## Phase 6 — reliability and release readiness

- Added focused tests for rate limiting, concurrency-slot release, and usage telemetry.
- Added service-level usage aggregation for administrator review.
- Fixed the start message to display the actual wallet balance.
- Agent fallback requests are still charged and recorded; the fallback bypasses only the cooldown for the same in-flight logical request.
- Release remains gated on test-bot/provider integration, persistent-volume verification, database backup/restore rehearsal, and production configuration review.
