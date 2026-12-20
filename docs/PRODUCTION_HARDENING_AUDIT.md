# Production hardening audit and implementation status

Audit date: 2026-12-20
Base branch: main
Working branch: codex/hardening-foundation-2026-12-20

This file records the initial findings and changes committed to the isolated development branch. It does not claim a successful live Telegram/OpenAI or Railway deployment test.

## Phase 1 — technical foundation

1. **Async provider calls** — Telegram handlers use AsyncOpenAI and await chat, vision, agent, and image-generation requests.
2. **SQLite concurrency** — each operation owns and closes its connection; async handlers call storage through asyncio.to_thread. WAL is enabled once at database initialization rather than renegotiated on every concurrent connection. A composite user/id index and a 30-second busy timeout are configured.
3. **Validation** — storage rejects unsupported roles and non-text message bodies; history limits are handled safely.
4. **Regression tests** — tests cover user/message lifecycle, history ordering and limits, invalid data, and concurrent writes from eight worker threads.
5. **Configuration and privacy** — credentials are environment variables, errors returned to users are generic, admin callbacks are authorized server-side, and pending Telegram updates are preserved.
6. **Persistent database** — DATABASE_PATH is configurable. Railway Volume setup is documented but has not been inspected or changed.
7. **CI** — GitHub Actions compiles Python and runs pytest. The previous workflow run failed during pytest; the latest commits trigger a new run and its result must be checked before this phase is declared validated.

## Phase 2 — AI services

1. **Text chat** — asynchronous Responses API requests with per-user history.
2. **Image understanding** — image downloads are checked against MAX_PHOTO_BYTES before encoding and sending to the vision model.
3. **PDF understanding** — text-based PDFs are extracted and summarized; actual downloaded file size and total page count are checked.
4. **Scanned PDFs** — the first MAX_SCANNED_PDF_PAGES (default 5) are rasterized and sent as multiple images to the vision model. Remaining pages are explicitly reported. Poppler is still required and not installed/verified by this repository change.
5. **Image generation** — validates that the provider returned image data before decoding and sending it.
6. **Smart modes** — think, research, debate, translate, rewrite, SEO, and code commands.
7. **Agent** — /agent can use the Responses API web_search_preview tool when AGENT_WEB_SEARCH is enabled (default true), and falls back to a non-web response if the web tool is unavailable. Live support, model access, citations and behavior require an API integration test.

## Remaining validation before production

- Confirm the latest GitHub Actions run is green and investigate any test failures.
- Run the bot with a separate test Telegram bot and test OpenAI credentials; verify text, vision, image generation, PDF, web-search agent, command routing, and admin allow/deny.
- Verify Railway Volume mount and DATABASE_PATH in a non-production service, then confirm data survives restart/redeploy.
- Confirm Poppler availability if scanned-PDF support is required.
- Add paid-credit, idempotency, refund, and subscription workflows only after product requirements and transactional tests are designed. They are not implemented here.
- Back up and inspect any existing database before production cutover. Do not point production at a new database path without an explicit migration/backup plan.

## Safety boundary

All changes remain on the development branch and in draft PR #1. The main branch and Railway production service have not been changed. No live integration test or deployment is claimed.
