# Production hardening audit and implementation status

Audit date: 2026-12-20
Base branch: main
Working branch: codex/hardening-foundation-2026-12-20

This file records the initial findings and changes committed to the isolated development branch. It does not claim a successful live Telegram/OpenAI or Railway deployment test.

## Phase 1 — technical foundation

1. **Async provider calls** — Telegram handlers use AsyncOpenAI and await chat, vision, agent, and image-generation requests.
2. **SQLite concurrency** — each operation owns and closes its connection; async handlers call storage through asyncio.to_thread. WAL is enabled once at database initialization rather than renegotiated on every concurrent connection. A composite user/id index and a 30-second busy timeout are configured.
3. **Validation** — storage rejects unsupported roles and non-text message bodies; history limits are handled safely.
4. **Regression tests** — five tests cover user/message lifecycle, history ordering and limits, invalid data, concurrent writes from eight worker threads, and zero-length history behavior.
5. **Configuration and privacy** — credentials are environment variables, errors returned to users are generic, admin callbacks are authorized server-side, and pending Telegram updates are preserved.
6. **Persistent database** — DATABASE_PATH is configurable. Railway Volume setup is documented but has not been inspected or changed.
7. **CI** — fixed Python module discovery by setting PYTHONPATH in GitHub Actions. Latest run for commit f52e28cc6f5823bc375a74e5bde24ace4a6cc70d completed successfully: compileall and pytest both passed.

## Phase 2 — AI services

1. **Text chat** — asynchronous Responses API requests with per-user history.
2. **Image understanding** — image downloads are checked against MAX_PHOTO_BYTES before encoding and sending to the vision model.
3. **PDF understanding** — text-based PDFs are extracted and summarized; actual downloaded file size and total page count are checked.
4. **Scanned PDFs** — the first MAX_SCANNED_PDF_PAGES (default 5) are rasterized and sent as multiple images to the vision model. Remaining pages are explicitly reported. Poppler is still required and not installed/verified by this repository change.
5. **Image generation** — validates that the provider returned image data before decoding and sending it.
6. **Smart modes** — think, research, debate, translate, rewrite, SEO, and code commands.
7. **Agent** — /agent can use the Responses API web_search_preview tool when AGENT_WEB_SEARCH is enabled (default true), and falls back to a non-web response if the web tool is unavailable. Live support, model access, citations and behavior require an API integration test.

## Remaining validation before production

- Run the bot with a separate test Telegram bot and test OpenAI credentials; verify text, vision, image generation, PDF, web-search agent, command routing, and admin allow/deny.
- Verify Railway Volume mount and DATABASE_PATH in a non-production service, then confirm data survives restart/redeploy.
- Confirm Poppler availability if scanned-PDF support is required.
- Add paid-credit, idempotency, refund, and subscription workflows only after product requirements and transactional tests are designed. They are not implemented here.
- Back up and inspect any existing database before production cutover. Do not point production at a new database path without an explicit migration/backup plan.

## Safety boundary

All changes remain on the development branch and in draft PR #1. The main branch and Railway production service have not been changed. No live integration test or deployment is claimed.


## Phase 3 — credits, activation and subscription foundations

1. Added wallet balances with a non-negative database constraint.
2. Added a credit ledger with unique idempotency references, balance-after snapshots, transaction kinds, and notes.
3. Added atomic credit spending and adjustments; repeated references do not debit or credit twice.
4. Added single-use activation keys. Only SHA-256 hashes are persisted; plaintext keys are displayed once to the administrator.
5. Added optional subscription durations and extension from an existing active expiry for the same plan.
6. Added configurable per-service credit costs in CREDIT_COSTS. Chat, vision, PDF, image, smart-mode and agent requests are charged through a common wrapper; provider failures receive a compensating credit refund.
7. Added /balance, /plans, /redeem, /key, and /credit.

## Phase 4 — admin controls

1. /admin and admin callbacks are restricted to configured ADMIN_IDS.
2. Dashboard statistics include registered users, message count, outstanding credits and active subscriptions.
3. Admin user list shows Telegram ID, username and balance.
4. Activation-key status list shows plan, credits, duration and status without exposing plaintext secrets.
5. /broadcast MESSAGE sends to registered users and reports successes/failures.
6. Added /key CREDITS DAYS [COUNT] [PLAN] and /credit USER_ID DELTA REASON.

## Phase 3/4 limitations and validation

- No online payment provider or payment webhook is integrated. Keys and credits are administered manually; no customer payment is accepted by this code.
- Subscription plans are metadata labels/durations attached to activation keys, not recurring billing contracts.
- Live Telegram delivery, API charging, and provider refund behavior still require a test bot and test API account.
- Verify the production SQLite backup and Railway Volume before schema rollout.


## Phase 5 — abuse protection and observability

1. Added per-user request cooldown and concurrent request ceilings around paid provider calls.
2. Added persistent usage-event telemetry with service, charged credits, success/failure and provider latency; user content and secrets are not logged.
3. Added administrator-only `/usage` and `/health` commands.
4. Added clearer insufficient-credit and rate/concurrency-limit feedback.
5. Added refund-failure critical logging and charged the agent's non-web fallback instead of allowing a free retry.

## Phase 6 — reliability and release readiness

1. Added tests for rate-limit enforcement, concurrency ceiling and cleanup after exceptions.
2. Added usage summary and per-service aggregation.
3. Added administrator-only activation-key revocation for keys that remain active.
4. Corrected the welcome message balance interpolation and ensured the agent fallback remains billable.
5. Documented environment controls and release gates.

## Phase 5/6 limitations

- Rate-limit and concurrency state are process-local; they reset on restart and are not coordinated between replicas.
- Usage telemetry is operational reporting, not a financial settlement or provider invoice reconciliation system.
- `/health` confirms the application can query its SQLite database; it does not perform a live OpenAI API health check.
- No payment gateway, webhook signature verification, automated subscription billing, distributed rate limiter, alerting integration, or Railway deployment is included.
- No production secrets, Railway variables, production database, or main branch were changed.
