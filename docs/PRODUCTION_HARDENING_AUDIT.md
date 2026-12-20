# Production hardening audit and implementation status

Audit date: 2026-12-20
Base branch: main
Working branch: codex/hardening-foundation-2026-12-20

This file records the initial findings and the changes now committed to the isolated development branch. It does not claim a successful live Telegram/OpenAI or Railway deployment test.

## Initial findings and implemented changes

1. **Blocking provider calls in async handlers** — replaced the synchronous OpenAI client with AsyncOpenAI and awaited chat, vision, agent, and image-generation calls.
2. **Shared SQLite connection/cursor** — replaced the process-global connection and cursor with a dedicated storage module. Each database operation opens and closes its own connection and is called from async handlers using asyncio.to_thread. WAL, a 30-second busy timeout, and synchronous=NORMAL are enabled.
3. **Existing database compatibility** — history queries use SQLite rowid, so the pre-existing conversations table without an explicit id column remains readable. The old duplicate database.py implementation was removed because main.py did not use it.
4. **Database location** — DATABASE_PATH is configurable and defaults to memory.db. README documents that Railway must mount a persistent Volume and set DATABASE_PATH under the mount path before production use. This volume configuration has not been verified or changed.
5. **Pending Telegram updates** — polling preserves pending updates by setting drop_pending_updates=False.
6. **Exception disclosure** — user-facing provider errors are generic; full exceptions are logged server-side.
7. **Temporary files** — photo, PDF, scanned-PDF image, and generated-image paths use temporary directories that clean up on exit.
8. **PDF limits and runtime dependency** — configurable upload-size and page-count limits are checked. Text PDFs are processed without Poppler. Scanned PDFs use pdf2image and require Poppler; the bot now reports a safe actionable error if rasterization fails. A production Poppler installation is not included or verified in this branch.
9. **Admin authorization** — ADMIN_IDS supports comma-separated Telegram numeric IDs with legacy ADMIN_ID fallback. Admin commands and all admin callback routes check the caller.
10. **CI and tests** — GitHub Actions runs Python compileall and pytest. Three storage tests cover user/message lifecycle, ordering/limits, and invalid roles. CI execution has not yet been observed for the latest commit.
11. **Documentation and hygiene** — added setup/deployment README and .gitignore; removed the unused duplicate database.py module.

## Remaining validation before production

- Obtain a successful GitHub Actions run for the latest head commit and resolve any failures.
- Run the bot with a separate test Telegram bot and test OpenAI credentials; test text, vision, image generation, PDF, command routing, and admin denial/allow flows.
- Verify Railway Volume mount and DATABASE_PATH in a non-production service, then confirm data survives restart/redeploy.
- Confirm Poppler availability if scanned-PDF support is required.
- Add paid-credit, idempotency, refund, and subscription workflows only after product requirements and transactional tests are designed. They are not implemented here.
- Back up and inspect any existing database before a production cutover. Do not point production at a new database path without an explicit migration/backup plan.

## Safety boundary

All changes remain on the development branch and in draft PR #1. The main branch and Railway production service have not been changed. No live integration test or deployment is claimed.
