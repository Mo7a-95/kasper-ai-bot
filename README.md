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
