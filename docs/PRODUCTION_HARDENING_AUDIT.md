# Production hardening audit

Audit date: 2026-12-20
Base branch: main
Working branch: codex/hardening-foundation-2026-12-20

This document records findings from the repository files inspected on the base branch. It is a remediation plan, not a claim that the application has been tested against live Telegram or OpenAI services.

## Confirmed findings

1. **Synchronous OpenAI calls inside async Telegram handlers**
   - `main.py` imports `OpenAI` and constructs a synchronous client.
   - `chat`, `analyze_photo`, `smart_command`, `agent`, `analyze_pdf`, and `generate_image` call synchronous SDK methods from async handlers.
   - Replace with `AsyncOpenAI` and await requests, or isolate blocking work in a bounded executor. Prefer the async client.

2. **SQLite database split**
   - `main.py` opens `memory.db` globally and uses a shared cursor.
   - `database.py` independently targets `kasper.db`.
   - The two modules therefore do not operate on the same database. Consolidate schema and access behind one storage module; use short-lived connections or a carefully serialized connection strategy.

3. **Non-persistent relative database path**
   - `memory.db` is a relative path, so its location depends on the process working directory.
   - Configure an explicit `DATABASE_PATH` under a Railway Volume mount (for example `/data/memory.db`) and fail startup when production persistence is required but the path is not on the mounted volume.
   - Do not add or alter a production volume automatically; confirm the Railway mount before enabling this requirement.

4. **Pending Telegram updates are discarded**
   - `app.run_polling(drop_pending_updates=True)` explicitly discards pending updates on startup.
   - Change this only after deciding the desired backlog behavior; default to preserving pending updates unless the product intentionally discards them.

5. **Sensitive exception details are sent to users**
   - Several handlers reply with `f"❌ {e}"`.
   - Send a generic Arabic error to the user and log the exception with a correlation/update identifier. Never log API keys or full request headers.

6. **Temporary-file cleanup is not guaranteed**
   - PDF and generated-image paths are removed only on successful paths in several handlers.
   - Use `try/finally` and unique temporary paths; enforce upload size, page-count, and image-pixel limits before expensive processing.

7. **PDF OCR/runtime dependency is not established**
   - `requirements.txt` includes `pdf2image`, but no Dockerfile or Railway config file was found at the repository root during this audit.
   - `pdf2image` requires Poppler at runtime. Either provision and verify Poppler in the deployment image or replace the rasterization path with a supported approach.

8. **Dependency versions are not fully reproducible**
   - `python-telegram-bot` is pinned, but `openai`, `pypdf`, `requests`, `Pillow`, and `pdf2image` are not all pinned to exact versions.
   - Introduce a tested lock/constraints file and run dependency/security checks in CI.

9. **Admin identity is hard-coded**
   - `ADMIN_ID` is embedded in source. Move it to validated environment configuration (for example `ADMIN_IDS`) and ensure every admin callback is authorized, not just the command that opens the panel.

10. **No request-level idempotency or usage accounting**
    - User requests are written to history before the provider call; failed requests can remain in conversation history.
    - Add request records with explicit states and atomic usage/balance reservation and settlement before introducing paid credits.

## Implementation order

1. Add validated configuration and persistent database path support.
2. Consolidate database access and add schema migrations plus WAL/foreign-key/busy-timeout settings.
3. Convert provider calls to `AsyncOpenAI`, add bounded timeouts/retries, and keep secrets out of user-facing errors.
4. Make temporary-file cleanup and attachment limits deterministic.
5. Add authorization checks to all admin callbacks and move admin IDs to environment variables.
6. Add tests for storage concurrency, request failures, restart recovery, attachment limits, and command authorization.
7. Add CI and a reproducible dependency lock.
8. Test in a separate Railway environment/service before any production cutover.

## Safety boundary

- This branch is isolated from `main`; no production deployment or Railway variable has been changed.
- Do not merge or deploy until automated tests pass and the Railway service has a confirmed persistent data mount (or a managed database migration plan).
- Live Telegram/OpenAI integration tests require explicit test credentials and should use a separate test bot and test service.
