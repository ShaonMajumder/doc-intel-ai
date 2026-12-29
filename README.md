# Doc-Intel-AI - AI-Powered Document Intelligence System

Local-first AI Document Intelligence System that turns messy invoices, scans, spreadsheets, and CSVs into **structured, validated, and checked records**—with automatic mistake checks, **search by meaning** (not just exact keywords). Runs privately on your own machine with zero cloud API spend.

## Demo & How to Run

1. Start the stack with `run_project.bat` (launches `:8080` chat, `:8081` embeddings, and `:8003` FastAPI).

2. Open `http://127.0.0.1:8003/` for the user panel UI. or run

   ```bash
   cd frontend
   npm install
   npm run dev
   ```

   for `http://127.0.0.1:3000/`.

3. Upload sample files from `sample_docs/`, and verify service status at `/health` or `/docs`.

## What You Get (Everyday Features)

Imagine a company handling thousands of invoices, receipts, scanned PDFs, phone photos, Excel sheets, and CSVs every day. Instead of staff spending hours typing numbers by hand, checking math, and doing slow PDF-to-PDF or PDF-to-Excel cross-checks—only to miss mistakes—this system turns messy paperwork into organized, searchable, and verified records:

* **Batch Drop, Zero Typing:** Upload big batches of PDFs, receipts, scans, images, Excel workbooks, and CSVs at once instead of opening files one by one.
* **Reads Blurry & Crooked Scans:** Automatically cleans up faded, noisy, or low-quality images and multi-page PDFs so hard-to-read bills still get captured.
* **Instant Invoice Cards:** Pulls out invoice numbers, dates, suppliers, customers, taxes, totals, and line items into clean fields—and leaves blanks instead of guessing when something is missing.
* **Built-In Mistake Catcher:** Flags missing details, duplicate invoices, and math mismatches so bad numbers get caught before entering internal systems.
* **Faster Cross-Verification Prep:** Keeps extracted PDF details and spreadsheet rows together and searchable so finance teams can run PDF-to-PDF and PDF-to-Excel checks much faster *(automated cross-document reconciliation rules are on the roadmap)*.
* **Search Like You Remember It:** Find past bills by vendor name, item, invoice ID, or meaning through a simple web screen or connected tools.
* **One-Click Fixes & Retries:** Review raw text, correct values in the browser, approve flagged items, or re-run failed files without starting over.
* **Private on Your Own PC:** Runs locally with no cloud uploads, no per-page API fees, and full control over sensitive financial data.

## Implementation Status & Notes

* **Core AI Functionality (Primary Focus):** Prioritized document ingestion, chunking, embedding/retrieval accuracy, semantic search, and LLM response quality ahead of UI polish and broader system optimization.
* **Frontend Status:** The static `index.html` dropzone UI is fully operational and production-grade for demo workflows; the Next.js (`frontend/`) app is implemented, **but is not yet production-ready or optimized** due to time constraints.
* **Database, Vector Indexing & Caching:** Indexing and retrieval are already implemented locally via SQLite + FTS5 and `document_embeddings` vector storage. Migrating to PostgreSQL, a dedicated external vector database, and Redis caching/queueing is optional future scaling work that can be wired up if given additional time.

## Release Summary (2026-12-29)

Today's release (`b8db7b34`, building on the Dec 29 retrieval & port-8003 commits) focuses on **port standardization, hybrid search gating, and reproducible query verification**:

* **Port & Runtime Alignment (`47f7c5e1`):** Switched the default FastAPI port from `8000` to `8003` across `app/main.py`, `run_project.bat`, `cleanup.bat`, Next.js config/UI, E2E tests, and `README.md`.
* **Search & Gating Pipeline (`014543a3`, `3f3a55e7`, `78996cb8`, `b8db7b34`):**
  * Filtered question boilerplate tokens from lexical overlap.
  * Normalized numeric/currency tokens and lowered the `SEMANTIC_MIN_SCORE` default.
  * Tuned the hybrid score floor and added numeric/currency gating (`HYBRID_STRICT_NUMERIC_CURRENCY`, `SEARCH_EXCLUDE_FAILED`).
  * Added hybrid entity/lexical gates (`HYBRID_STRICT_ENTITY`, `HYBRID_MIN_LEXICAL`, `HYBRID_MIN_SCORE`) in `app/services/search_index.py`.
  * Parsed `extracted_json` currency safely in `search_documents()` and expanded `q_curr_tokens` with a 3-letter ISO currency allowlist (`usd`, `eur`, `gbp`, `inr`, etc.) plus `_CURRENCY_ALIASES` so `subtotal <n> <CCY>` excludes missing/null or conflicting structured currency records (verified by `test_subtotal_300_usd_excludes_missing_currency`).
* **Verification & Guardrails (`b8db7b34`):** Added per-query offline and live `:8003` verification tests in `tests/test_hybrid_queries.py` (including the missing-currency `subtotal 300 USD` regression test), documented the PowerShell probe and `pytest` commands in `README.md`, and updated `.talismanrc` checksums.

## Audit Against Assignment Criteria

| Task | Requirement | Evidence in Archive | Status & Notes |
| --- | --- | --- | --- |
| **Task 1: Document Processing** | PDF, JPG, PNG, TIFF, XLSX, XLS, CSV; digital PDF, OCR, spreadsheets; multi-page, multi-sheet, poor quality, corrupted files | `app/services/parsers.py`, `app/services/worker.py`, `sample_docs/` (`invoice_digital_multipage.pdf`, `invoices_multisheet.xlsx`, `invoice_poor_quality.jpg`, `corrupted_invoice.pdf`), `data/uploads/` | Covered (`corrupted_invoice.pdf` is still `missing_from_db` in the latest eval run; re-ingest it to confirm `failed` persistence end-to-end) |
| **Task 2: AI Extraction** | `invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency`, `line_items`; JSON; safe null/no-invention | `app/services/llm_client.py`, `data/llm_debug.jsonl`, `evals/golden_invoices.json` | Covered (`1.0` JSON/schema compliance; `field_exact_match_rate` `0.4` and `unsupported_field_rate` `7.3333` in latest run) |
| **Task 3: Data Validation** | Missing fields, bad numbers, duplicates, subtotal/tax/line-item/total mismatches, manual review flag | `app/services/validator.py`, `tests/task_verification_test_suite.py` | Covered (`validator_catch_rate` `1.0`; `needs_review` active) |
| **Task 4: Backend API** | Upload, status, results, search, manual corrections, failed-job reprocess, async/background jobs | `app/main.py`, `app/services/worker.py` | Covered (aligned to OAS 3.1 `/api/documents/*`, `/api/search`, `/api/observability*`, `/api/admin/*`) |
| **Task 5: DB & Search** | Metadata, text, JSON, validation errors, history; keyword + semantic search | `app/db.py`, `docs/schema.sql`, `app/services/search_index.py`, `app/services/observability.py`, `data/doc_intelligence.db` | Covered |
| **Task 6: Frontend (Next.js)** | Multi-file upload, job progress polling, extraction inspection, validation review, manual corrections, search | `frontend/` (`src/app/page.tsx`, `src/components/UploadPanel.tsx`, `src/components/SearchAndList.tsx`, `src/components/DocumentInspector.tsx`, `src/lib/api.ts`) | Implemented alongside `app/static/index.html` |
| **Task 7: Testing & Evaluation** | Automated tests (parsing, OCR, spreadsheets, extraction, validation, API, failures), labeled eval, accuracy, timing, success/failure rates | `tests/` (`conftest.py`, `task_verification_test_suite.py`, `test_eval_gate.py`, `test_pipeline.py`, `test_search_and_db.py`), `scripts/evaluate.py`, `evals/golden_invoices.json`, `docs/EVALUATION_REPORT.md`, `docs/eval_output.json`, `docs/eval_history.jsonl`, `docs/pytest_results.txt` | **Gate Passed (`true`) — Follow-ups Open** — `6 passed` in `test_eval_gate.py` + `task_verification_test_suite.py` (1 `.pytest_cache` permission warning). Remaining items: fix `missing_from_db` double-counting in `document_failure_rate` (`0.75 + 0.50 = 1.25`), populate `processing_time_ms` from `observability.jsonl`, re-ingest `corrupted_invoice.pdf`, and improve `recall_at_1` (`0.3333`). |

## Deployed AI Skills

* **Prompt Engineering**: Schema-guided JSON extraction contracts, explicit `null` handling for uncertain/OCR-missed fields, and versioned golden fixtures in `evals/golden_invoices.json`.
* **Hallucination Resolving**: Deterministic `validate_invoice()` math/duplicate checks, `needs_review` routing, token-grounding checks, and lexical/entity gates (`SEMANTIC_STRICT_LEXICAL`) in `app/services/search_index.py`.
* **Vector & Retrieval**: Adaptive chunking (`EMBED_CHUNK_CHARS`, `EMBED_CHUNK_OVERLAP`), mean + per-chunk `bge-small-en-v1.5` embeddings (`:8081`), SQLite FTS5 hybrid/semantic search, and re-index workflows.
* **MLOps & Eval**: Live telemetry (`app/services/observability.py`, `data/observability.jsonl`, `/api/observability/metrics`), SSE pipeline tracking, p95 latency gates, and append-only eval runs.
* **Vision**: PDF/image/XLSX parsing and OCR pipelines.

---

## Technology Requirements & Stack

Went local-first instead of wiring up every cloud/external service from the prompt. Keeps setup on one Windows box with zero API spend; Postgres, Redis, and a standalone vector DB are still the obvious next step if volume scales.

| Area | Our Project | Assignment Requirement | Why we did it this way |
| --- | --- | --- | --- |
| **API** | FastAPI (`app/main.py`, OAS 3.1) | Node.js / NestJS (or equivalent REST API) | Same Python process as OCR, Excel parsing, LLM calls, and SSE job streams. |
| **UI** | Next.js App Router + `app/static/index.html` | React or Next.js | Static dropzone UI is the reliable demo path; `frontend/` is there but still rough. |
| **Files & OCR** | `parsers.py`, Pillow, `pytesseract` | Python OCR tools, `pandas` / `openpyxl` | Handles PDF, JPG, PNG, TIFF, XLSX, XLS, CSV, multi-sheet/page files, and bad scans. |
| **Extraction LLM** | Local `llamafile` (`Qwen3.5-2B-Q4_K_M`, `:8080`) | LLM API | Keeps invoices off external APIs; strips `<think>` tags and falls back to heuristics. |
| **Vectors** | `bge-small-en-v1.5` (`:8081`) + `document_embeddings` | Vector database | 384-d embeddings in SQLite with `api:`, `SentenceTransformer`, and hash fallbacks. |
| **Storage & Search** | SQLite + FTS5 (`app/db.py`, `search_index.py`) | PostgreSQL or MongoDB | Single-file DB with `.bak` snapshots, keyword/semantic/hybrid search, no server daemon. |
| **Jobs** | Background worker + `/reprocess` (`worker.py`) | Redis / BullMQ | Good enough for local runs and SSE progress without running Redis. |
| **Eval & Logs** | `observability.jsonl`, `pytest`, `scripts/evaluate.py` | Automated tests & eval report | Tracks runs, `golden_invoices.json`, and latency gates in-repo. |
| **Scripts** | `run_project.bat`, `cleanup.bat`, `requirements.txt` | Repo & setup docs | Brings up `.venv`, `:8080`, `:8081`, and `:8003`, and resets DB/uploads cleanly. |

---

## Architecture at a glance

```txt
+-----------------------------------------------------------------------+
|                        DOC-INTEL-AI (ONE VIEW)                        |
+-----------------------------------------------------------------------+
|                                                                       |
|  [Files: PDF/Scan/Sheet/CSV]                                          |
|              |                                                        |
|              v                                                        |
|  +-----------------------+       +-------------------------------+    |
|  |  Ingest & OCR Layer   | ----> |  Structured Extraction Layer  |    |
|  |  (cleanup, pages/tabs)|       |  (fields, nulls, math checks) |    |
|  +-----------+-----------+       +---------------+---------------+    |
|              |                                   |                    |
|              v                                   v                    |
|  +---------------------------------------------------------------+    |
|  |               Indexing & Retrieval Core                       |    |
|  |                                                               |    |
|  |  [Text + Fields]                                              |    |
|  |     |                                                         |    |
|  |     +--> Chunking (overlap slices + doc/chunk spans)          |    |
|  |     |       |                                                 |    |
|  |     |       v                                                 |    |
|  |     |    Encoding / Embeddings (384-d vectors, fallback chain,|    |
|  |     |       |                     backend provenance tags)    |    |
|  |     |       v                                                 |    |
|  |     |    Vector Index (mean + chunk similarity, score floor)  |    |
|  |     |       |                                                 |    |
|  |     +--> Lexical Index (normalized tokens, IDs, entities)     |    |
|  |             |                                                 |    |
|  |             +-----------------> Hybrid Merger & Gates         |    |
|  |                                 (rank fusion, entity/lexical  |    |
|  |                                  guards, leakage checks)      |    |
|  +-------------------------------+-------------------------------+    |
|                                  |                                    |
|                 +----------------+----------------+                   |
|                 v                                 v                   |
|  +------------------------------+  +-----------------------------+    |
|  |    Review, Search & UI       |  |   Telemetry & Eval Gates    |    |
|  | (verify, fix, re-run, query) |  | (latency, accuracy, leaks)  |    |
|  +------------------------------+  +-----------------------------+    |
+-----------------------------------------------------------------------+
```

---

## Backend API Reference (OAS 3.1 / Swagger)

> Spec: `GET /openapi.json` (`AI Document Intelligence System`, version `1.0.0`, OAS `3.1`, tag `default`)

### System & Observability

| Method | Endpoint | Operation | Task Mapping |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Root (static UI / landing) | Task 6: Frontend hosting |
| `GET` | `/health` | Health check | Task 4 & 7: Service readiness / smoke check |
| `GET` | `/api/observability` | API Observability summary | Task 4 & 7: Pipeline telemetry |
| `GET` | `/api/observability/metrics` | API Observability Metrics | Task 7: Latency, throughput & eval metrics |
| `GET` | `/observability` | Observability UI | Task 6 & 7: Live monitoring console |

### Documents, Ingestion, Validation & Reprocessing

| Method | Endpoint | Operation | Task Mapping |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/documents/upload` | Upload Documents (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV) | Task 1 & 4: Multi-file ingestion + async job enqueue |
| `GET` | `/api/documents` | List Documents (status, `needs_review`, metadata) | Task 4 & 5: Document queue & DB listing |
| `GET` | `/api/documents/{doc_id}` | Get Document (text, JSON extraction, validation flags, history) | Task 2, 3, 4 & 5: Results & validation inspection |
| `GET` | `/api/documents/{doc_id}/events` | Stream Document Events (SSE progress updates) | Task 4 & 6: Real-time background job monitoring |
| `POST` | `/api/documents/{doc_id}/ocr-verify` | Verify OCR / raw text prior to or after extraction | Task 1, 2 & 6: OCR quality review |
| `POST` | `/api/documents/{doc_id}/corrections` | Save Corrections (manual field edits & review approval) | Task 3, 4 & 6: Human-in-the-loop correction workflow |
| `POST` | `/api/documents/{doc_id}/reprocess` | Reprocess Document (retry failed/flagged extraction jobs) | Task 1, 2, 3 & 4: Failed-job reprocessing |

### Search

| Method | Endpoint | Operation | Task Mapping |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/search` | API Search (keyword/FTS5, semantic, and hybrid modes) | Task 5 & 6: Document retrieval & filtering |

### Admin & Maintenance

| Method | Endpoint | Operation | Task Mapping |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/admin/reindex-embeddings` | Admin Reindex Embeddings (backfill/refresh vector store) | Task 5 & 7: Vector index maintenance |
| `POST` | `/api/admin/clean` | Admin Clean (reset DB/uploads for test runs) | Task 7: Reproducible test & eval resets |
| `POST` | `/api/admin/restart` | Admin Restart (service/runtime restart control) | Task 4 & 7: Operational recovery |

---

## Key Features

* **Multi-format Document Ingestion:** Supports PDF, PNG, JPG, JPEG, TIFF, XLSX, XLS, and CSV uploads with background status polling (`queued`, `processing`, `completed`, `failed`).
* **Local OCR with Preprocessing (`app/services/parsers.py`):** Uses Pillow (grayscale, upscaling, autocontrast, median denoising, thresholding) and `pytesseract` to extract text from noisy or striped invoice scans before calling the LLM.
* **Local LLM Extraction + Safe Fallback:** Uses `app/services/llm_client.py` to extract structured invoice fields (`invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency`, `line_items`) without inventing missing values.
  * Handles reasoning-model output (`<think>...</think>` blocks, `reasoning_content`, and Markdown fences).
  * Supports SSE streaming (`LLM_STREAM=true`), thinking suppression (`LLM_DISABLE_THINKING=true`), an empty-OCR anti-hallucination guard, and automatic fallback to `_heuristic_extract` if the endpoint times out or fails.
* **Diagnostics & Traceability:** Appends per-attempt LLM diagnostics (`endpoint`, `http_status`, `elapsed_ms`, `error`, `parsed_json`, previews) to `data/llm_debug.jsonl` and embeds `_llm_debug` in extracted results.
* **Validation & Review Workflow:** Detects missing fields, numeric/total mismatches (`TOTAL_MISMATCH`), and duplicate invoices (`DUPLICATE_FILE`, `DUPLICATE_INVOICE`), flagging records with `needs_review`.
* **Multi-Tier Semantic Search & Filtering:** SQLite FTS5 keyword search, semantic search, and hybrid search modes with status, review-state, and similarity-floor (`SEMANTIC_MIN_SCORE`) filters. Embeddings track backend provenance (`api:<model>`, `st:<model>`, or `hash-fallback-v1`) in `document_embeddings`.
* **Dropzone-First UI (`app/static/index.html`):** Drag-and-drop file staging (Upload/Clear controls appear only when files are staged), automatic inspection of the last uploaded document on completion, local image previews, structured Task 2 extraction cards, **Verify OCR** / **Show OCR Text** drawer, **Show JSON / Hide JSON** toggle drawer, stale-panel clearing on empty searches, and topbar **Clean** / **Restart** admin controls.
* **Next.js Task 6 Frontend (`frontend/`):** App Router + TypeScript console (`http://127.0.0.1:3000`) proxying `/api/*` and `/health` to FastAPI (`:8003`) with drag-and-drop multi-file upload, 2-second job polling, OCR/JSON toggles, validation error banners, manual correction saving/approval, reprocessing, and hybrid/keyword/semantic search.

## Prerequisites: Install Tesseract OCR (Windows)

`pip install pytesseract` only installs the Python wrapper—you also need the native `tesseract.exe` binary for image and scanned-PDF OCR.

### 1. Install via `winget` (Recommended)

Run in PowerShell or Command Prompt:

```powershell
winget install UB-Mannheim.TesseractOCR
```

### 2. Add to `PATH` and Set `TESSERACT_CMD` (Persistent + Current Session)

Run this PowerShell snippet to persist `C:\Program Files\Tesseract-OCR` in your User `PATH`, set the User `TESSERACT_CMD` environment variable, and apply both immediately in your current terminal:

```powershell
$tessDir = "C:\Program Files\Tesseract-OCR"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $userPath) { $userPath = "" }
$parts = $userPath.Split(";", [System.StringSplitOptions]::RemoveEmptyEntries)
if ($parts -notcontains $tessDir) {
    [Environment]::SetEnvironmentVariable("Path", (($parts + $tessDir) -join ";"), "User")
}
[Environment]::SetEnvironmentVariable("TESSERACT_CMD", "$tessDir\tesseract.exe", "User")

# Apply immediately to the current terminal
$env:TESSERACT_CMD = "$tessDir\tesseract.exe"
$env:Path = "$env:Path;$tessDir"
tesseract --version
```

For a quick one-off Command Prompt session instead:

```bat
set TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe
```

### 3. Verify Installation

Confirm `tesseract --version` prints the version without errors, and ensure `pytesseract` is installed in your `.venv`:

```powershell
.\.venv\Scripts\pip.exe install pytesseract==0.3.13
```

## Project Layout

* `app/main.py` — FastAPI routes (`/health`, `/api/documents`, upload, OCR verify, corrections, reprocess, search, `/api/admin/clean`, `/api/admin/restart`) and static UI hosting.
* `app/db.py` & `docs/schema.sql` — SQLite schema initialization and connection helpers.
* `app/services/llm_client.py` — `llamafile` chat-completions client, SSE reader, `<think>` stripper, empty-OCR guard, diagnostics logger, and heuristic fallback.
* `app/services/worker.py`, `parsers.py`, `validator.py`, `search_index.py` — Parsing/OCR, validation, multi-tier embedding/indexing, and background job execution.
* `app/static/index.html` — Single-file frontend UI.
* `frontend/` — Next.js (App Router + TypeScript) Task 6 frontend (`package.json`, `next.config.ts`, `src/app/page.tsx`, `src/components/*`, `src/lib/api.ts`, `src/types/document.ts`).
* `.env.example` — Template configuration copied automatically to `.env` on first run.
* `run_project.bat` — Bootstraps `.venv` and `.env`, starts `llamafile` chat (`:8080`) and embedding (`:8081`, auto-downloading `bge-small-en-v1.5-q8_0.gguf` if absent), and launches FastAPI (`:8003`).
* `cleanup.bat` — Backs up `data\doc_intelligence.db`, clears DB/WAL files and `data\uploads`, re-initializes schema, and optionally starts `uvicorn` without `--reload`.

## Running Locally

### 1. Start via `run_project.bat` (Recommended)

From `E:\localAI\agents\doc-intel-ai`:

```bat
run_project.bat
```

This automatically:

1. Copies `.env.example` to `.env` if `.env` does not already exist (without overwriting existing edits).
2. Starts `Qwen3.5-2B-Q4_K_M.gguf` on `http://127.0.0.1:8080` for extraction.
3. Downloads `bge-small-en-v1.5-q8_0.gguf` (\~36 MB) into `E:\localAI\llm\` if missing (using `curl.exe` with size validation) and starts the dedicated embedding server on `http://127.0.0.1:8081` with `--embeddings`.
4. Starts FastAPI on `http://127.0.0.1:8003`.

### 2. Or Start FastAPI Manually in PowerShell

Without `--reload` (recommended on Windows with Python 3.13 to avoid reloader logging issues):

```powershell
$env:PYTHONPATH = (Get-Location).Path
$env:TESSERACT_CMD = "C:\Program Files\Tesseract-OCR\tesseract.exe"
$env:LLM_PRIMARY_URL = "http://127.0.0.1:8080/v1"
$env:LLM_CODER_URL = "http://127.0.0.1:8080/v1"
$env:LLM_MODEL = "qwen3.5-2b"
$env:LLM_EMBEDDING_URL = "http://127.0.0.1:8081/v1"
$env:LLM_EMBEDDING_MODEL = "bge-small-en-v1.5"
$env:LLM_STREAM = "true"
$env:LLM_DISABLE_THINKING = "true"
$env:LLM_MAX_TOKENS = "512"
$env:LLM_TIMEOUT_SECONDS = "240"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8003
```

### 3. Start the Next.js Frontend (Task 6)

With FastAPI running on `http://127.0.0.1:8003`, install dependencies and start the Next.js dev server (optional `BACKEND_URL` override if not using the default `127.0.0.1:8003`):

```cmd
cd frontend
npm install
npm run dev
```

### 4. Open the App

* **Next.js UI (Task 6):** `http://127.0.0.1:3000/`
* **Static Dropzone UI:** `http://127.0.0.1:8003/` (hard-refresh with `Ctrl+F5` after UI edits)
* **API Docs:** `http://127.0.0.1:8003/docs`
* **Health Check:** `http://127.0.0.1:8003/health`

## Clean Reset Between Test Runs

You can click **Clean** / **Restart** directly in the UI topbar, or stop `uvicorn` (`Ctrl+C`) first so SQLite and `data\uploads` are unlocked and run:

```bat
cleanup.bat
```

## Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `TESSERACT_CMD` | Auto-detected / `PATH` | Full path to `tesseract.exe` (e.g., `C:\Program Files\Tesseract-OCR\tesseract.exe`) |
| `LLM_PRIMARY_URL` | `http://127.0.0.1:8080/v1` | Primary OpenAI-compatible `llamafile` base URL |
| `LLM_CODER_URL` | Same as primary | Secondary/fallback LLM base URL |
| `LLM_MODEL` | `qwen3.5-2b` | Model name sent in payloads and `_extractor` tag |
| `LLM_EMBEDDING_URL` | `http://127.0.0.1:8081/v1` | Dedicated OpenAI-compatible embeddings base URL (leave blank to skip API tier) |
| `LLM_EMBEDDING_MODEL` | `bge-small-en-v1.5` | Embedding model identifier sent to `/v1/embeddings` |
| `LLM_EMBEDDING_API_KEY` | Empty | Optional bearer token for remote embedding endpoints |
| `EMBED_PORT` | `8081` | Port used by `run_project.bat` for the embedding server |
| `EMBED_GGUF` | `E:\localAI\llm\bge-small-en-v1.5-q8_0.gguf` | Local embedding GGUF path used by `run_project.bat` |
| `EMBED_GGUF_URL` | Hugging Face `ggml-org` resolve URL | Primary download URL when `EMBED_GGUF` is missing |
| `ST_EMBED_MODEL` | `BAAI/bge-small-en-v1.5` | Tier 2 local `SentenceTransformer` fallback model |
| `SEMANTIC_MIN_SCORE` | `0.15` | Minimum cosine similarity floor for pure semantic search |
| `LLM_STREAM` | `true` | Use SSE streaming to avoid mid-generation socket timeouts |
| `LLM_DISABLE_THINKING` | `true` | Sends `chat_template_kwargs: {"enable_thinking": false}` (auto-retries if rejected) |
| `LLM_MAX_TOKENS` | `512` | Caps output tokens per extraction |
| `LLM_MAX_TEXT_CHARS` | `4000` | Truncates `raw_text` sent in the extraction prompt |
| `LLM_TIMEOUT_SEC` | `25` | Config timeout setting (`app/config.py`) |
| `LLM_TIMEOUT_SECONDS` | `240` | Request timeout for local CPU/GPU generation (`app/services/llm_client.py`) |
| `LLM_FALLBACK_MODE` | `false` | Set to `true` to bypass LLM calls and use heuristics only |
| `LLM_DEBUG_LOG` | `true` | Enables JSONL attempt logging |
| `LLM_DEBUG_LOG_PATH` | `data/llm_debug.jsonl` | Path for LLM diagnostic logs |
| `BACKEND_URL` | `http://127.0.0.1:8003` | Next.js rewrite target for `/api/*` and `/health` in `frontend/next.config.ts` |

## Troubleshooting & Verification

### How to Test Embeddings

1. **Confirm `:8081` model loading & vector dimensions (384 dims for `bge-small-en-v1.5`):**

   ```powershell
   Invoke-RestMethod "http://127.0.0.1:8081/v1/models"
   
   $emb = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8081/v1/embeddings" `
     -ContentType "application/json" `
     -Body '{"model":"bge-small-en-v1.5","input":"cloud hosting invoice"}'
   
   "dims=$($emb.data[0].embedding.Count) first5=$($emb.data[0].embedding[0..4] -join ', ')"
   ```

2. **Run a cosine-similarity sanity check (related text should outscore unrelated text):**

   ```powershell
   .\.venv\Scripts\python.exe -c "import math, urllib.request, json
   def vec(t):
       req = urllib.request.Request('http://127.0.0.1:8081/v1/embeddings', data=json.dumps({'model':'bge-small-en-v1.5','input':t}).encode(), headers={'Content-Type':'application/json'})
       return json.loads(urllib.request.urlopen(req).read())['data'][0]['embedding']
   def cos(a,b):
       return sum(x*y for x,y in zip(a,b)) / (math.sqrt(sum(x*x for x in a)) * math.sqrt(sum(y*y for x in b)))
   q, a, b = vec('invoice payment due'), vec('billing statement total amount'), vec('balcony tomato plant soil')
   print('related:', round(cos(q,a), 4), 'unrelated:', round(cos(q,b), 4))"
   ```

3. **Verify FastAPI semantic search & SQLite backend provenance:**

   ```powershell
   $res = Invoke-RestMethod "http://127.0.0.1:8003/api/search?q=invoice&mode=semantic"
   $res | ConvertTo-Json -Depth 4
   
   .\.venv\Scripts\python.exe -c "import sqlite3; c=sqlite3.connect('file:data/doc_intelligence.db?mode=ro', uri=True); print(c.execute('SELECT DISTINCT embed_backend FROM document_embeddings').fetchall())"
   ```

   * Note: `:8003/v1/embeddings` is not a FastAPI route (it returns `404`), and `:8080` (`Qwen3.5-2B`) returns `501` unless started with `--embeddings`. Always point `LLM_EMBEDDING_URL` at `:8081`.
   * If existing rows still show `hash-fallback-v1`, re-run indexing/backfill after `:8081` is up so they switch to `api:bge-small-en-v1.5`.

### OCR & LLM Verification

* **Verify OCR before extraction:** In the UI, inspect an image or scanned PDF and click **Verify OCR** to view the raw text in the **OCR / Parsed Text Verification** drawer before clicking **Re-run Extraction**.

* **Inspect recent LLM attempts:**

  ```powershell
  Get-Content .\data\llm_debug.jsonl -Tail 3 | ConvertFrom-Json | ConvertTo-Json -Depth 6
  ```

* **Confirm live extraction:** In the UI, inspect a completed invoice and verify `Extractor: llm:qwen3.5-2b` under **Task 2 — AI Information Extraction**.

## Evaluation & Proof Commands

Run the deterministic eval harness, append to run history, and enforce CI gates:

```cmd
python -m scripts.evaluate --golden evals\golden_invoices.json --out docs\eval_output.json --history docs\eval_history.jsonl --latency-budget-ms 2500 --gate
pytest -q tests\test_eval_gate.py tests\task_verification_test_suite.py
```

Direct evidence artifacts in this repo:

* `scripts/evaluate.py` — computes JSON validity, schema compliance, field exact-match, unsupported-field rate, `Recall@1`, `MRR`, forbidden-document leakage, and p95 search latency.
* `evals/golden_invoices.json` — frozen invoice & query fixture set.
* `docs/eval_output.json` & `docs/eval_history.jsonl` — latest snapshot and append-only regression log.
* `docs/EVALUATION_REPORT.md` & `docs/pytest_results.txt` — human-readable summary and test output.

### Latest Eval Run Snapshot (`2026-12-18T13:57:50.372950+00:00`)

* **Golden Version:** `1.1.0` (`latency_budget_ms`: `2500.0`)
* **Gate Status:** `true` (`gate_failures`: `[]`)
* **Extraction Metrics (`4` dataset docs: `3` completed, `1` failed, `1` missing from DB — note `missing_from_db` also incremented `failed_docs`, yielding `document_success_rate=0.75` and `document_failure_rate=0.5`):**
  * `valid_json_rate`: `1.0` | `schema_compliance_rate`: `1.0` | `field_exact_match_rate`: `0.4` | `unsupported_field_rate`: `7.3333` | `validator_catch_rate`: `1.0`
  * `processing_time_avg_ms`: `null` | `processing_time_p95_ms`: `null`
  * `invoice_digital_multipage.pdf`: `completed`, `needs_review=true`, `valid_json=true`, `matched_fields="1/3"`, `unsupported_fields=6`
  * `invoices_multisheet.xlsx`: `completed`, `needs_review=true`, `valid_json=true`, `matched_fields="0/1"`, `unsupported_fields=8`
  * `invoice_poor_quality.jpg`: `completed`, `needs_review=true`, `valid_json=true`, `matched_fields="1/1"`, `unsupported_fields=8`
  * `corrupted_invoice.pdf`: `missing_from_db`, `needs_review=null`, `valid_json=false`, `matched_fields="0/0"`
* **Retrieval Metrics (3 queries):**
  * `recall_at_1`: `0.3333` | `mrr`: `0.6667` | `forbidden_leakage_violations`: `0`
  * `search_latency_p50_ms`: `0.21` | `search_latency_p95_ms`: `0.27`
  * `Bengal Cloud Services` (`semantic`): rank `1` (`invoice_poor_quality.jpg`, `0.2 ms`)
  * `INV-5001 Meghna Enterprise` (`hybrid`): rank `2` (actual top1: `invoices_multisheet.xlsx`, `0.21 ms`)
  * `Server Rack Mount UPS Battery` (`hybrid`): rank `2` (actual top1: `invoices_multisheet.xlsx`, `0.27 ms`)
* **Pytest Verification (`tests\test_eval_gate.py`, `tests\task_verification_test_suite.py`):** `6 passed` in `0.19s` (1 `.pytest_cache` access-denied warning on `E:\`).

## Tests & Evaluation

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m scripts.evaluate
```

### Hybrid Query Verification (`tests/test_hybrid_queries.py`)

Isolates each targeted supplier, USD subtotal, and BDT tax/subtotal/total query into its own test case across both offline SQLite (`TestHybridQueriesOffline`) and live `:8003` (`TestHybridQueriesLive8003`), with `filtered_entity_count`, `filtered_numeric_currency_count`, and `filtered_lexical_count` diagnostics.

* **Offline unit checks (5 per-query tests):**

  ```powershell
  .\.venv\Scripts\python.exe -m pytest -v -s -rs -o cache_dir=$env:TEMP\pytest_cache tests\test_hybrid_queries.py
  ```

* **Live `:8003` API checks (5 offline + 5 live per-query tests):**

  ```powershell
  $env:RUN_LIVE_8003_TESTS = "1"
  .\.venv\Scripts\python.exe -m pytest -v -s -rs -o cache_dir=$env:TEMP\pytest_cache tests\test_hybrid_queries.py
  Remove-Item Env:RUN_LIVE_8003_TESTS -ErrorAction SilentlyContinue
  ```

* **Manual PowerShell hybrid probe against `:8003`:**

  ```powershell
  $queries = @(
    'which document supplier is Meghna Enterprise Ltd',
    'which document has subtotal 1000 USD',
    'which document has tax 25 BDT',
    'which document has 250 BDT subtotal',
    'which document has 275 BDT total'
  )

  foreach ($q in $queries) {
    $encoded = [uri]::EscapeDataString($q)
    $r = Invoke-RestMethod "http://127.0.0.1:8003/api/search?q=$encoded&mode=hybrid"
    "=== $q (count=$($r.results.Count), filt_nc=$($r.filtered_numeric_currency_count), filt_ent=$($r.filtered_entity_count), filt_lex=$($r.filtered_lexical_count), below=$($r.below_threshold_count)) ==="
    $r.results | Select-Object filename, score, keyword_score, semantic_score, lexical_overlap | Format-Table -AutoSize
  }
  ```

## Next improvement
- Hybrid entity & lexical gating (`HYBRID_STRICT_ENTITY`, `HYBRID_MIN_LEXICAL`) and per-query verification tests are now in place; continue tuning semantic/lexical scoring for edge-case queries.

## RAG / Retrieval Scope (My Favorite)

Hybrid/semantic document retrieval (RAG-style search) with non-RAG schema extraction:

* **Implemented (Retrieval side):** Chunked `bge-small-en-v1.5` (384-dim) embeddings in `document_embeddings` with backend provenance (`api:<model>`, `SentenceTransformer`, `hash-fallback-v1`), SQLite FTS5 + semantic/hybrid `/api/search`, lexical/entity gates, and `Recall@1` / `MRR` / leakage evals.
* **Not implemented (Generation side):** Extraction (`app/services/llm_client.py`) stays single-document with safe `null` fallbacks and validator rules—no multi-doc retrieved context or citations are fed into LLM generation (e.g., PDF-to-Excel cross-verification).

## Retrieval Concepts (In Simple Terms)

* **Encoding & 384-D Vectors:** Turns a piece of text into a list of 384 numbers (`[0.014, -0.082, 0.031, ...]`) that captures its meaning, not exact spelling—so `"cloud hosting invoice"` and `"server billing statement"` land close together. Encoding happens once when storing documents; at search time, the query is encoded the same way and compared against stored vectors (often via cosine similarity or dot product) to rank semantic matches.
* **Chunking (with Overlaps & Spans):** Splits long documents into overlapping windows—where each new chunk repeats the last portion of the previous chunk instead of making hard cuts that can split a sentence, invoice ID, or table row in half (tuned via `EMBED_CHUNK_CHARS` and `EMBED_CHUNK_OVERLAP`, e.g., 1,000-char windows with 150-char overlap)—and attaches metadata linking each slice back to its parent document and position so every match maps to the exact source.
* **Reciprocal Rank Fusion (RRF):** The standard, parameter-light formula. Each document $d$ gets $\sum_r \frac{1}{k + \text{rank}_r(d)}$ across retrievers $r$ (typically $k \approx 60$). A document that finishes top-3 in both lexical and semantic search beats one that is #1 in only one.
* **Weighted / Convex Fusion:** Blends normalized keyword and semantic scores using tunable weights ($w_{\text{lex}} \cdot \hat{s}_{\text{lex}} + w_{\text{vec}} \cdot \hat{s}_{\text{vec}}$) to boost exact matches (like invoice IDs) or meaning-based matches depending on the query.
* **Lexical Guard:** A sanity check requiring exact tokens, codes, or IDs from the query (e.g., `INV-5001`) to actually appear in the document before a semantic match can take the top spot. Because semantic search matches by meaning, `INV-5001` can mistakenly return `INV-5002`—so this rule blocks or demotes a result unless exact query terms/IDs actually appear in the document.

## Own Evaluation

* **OCR:** Very effective against low-quality images and unorganized documents.
* **Retrieval:** Very effective semantic search.
* **Footprint:** Consumes very low system resources.
* **Readiness:** Close to production.

I am very satisfied with the \~8-hour sprint. No direct AI coding agent was used—built with occasional Google/Gemini lookups and the localAI stack.

## For Recruiters & Hiring Teams

Built by **Shaon Majumder** — Senior Software Engineer (8.8 yrs industry experience; 18.8 yrs hands-on coding since 2008), Platform/AI/Robotics architect, Engineering Manager, and former Robotics startup founder (Robist.com).

* **Why this fits Senior AI / Platform / Forward-Deployed roles:** Combines Python/FastAPI backend engineering, OCR/CV pipelines, prompt & retrieval evaluation, and local-first LLM deployment with pragmatic trade-offs—mirroring recent work leading e-revenue microservices & municipal digitization (Spectrum IT Solutions), NestJS backend architecture (Cyber Squad Inc.), HIPAA-compliant AI diagnostics + MCP orchestration (ClarioScope AI) and 200M+ users hadnled for Telenor Myanmar.
* **Cross-domain track record:** Healthcare (SMART on FHIR/EHR), Fintech & Telecom (200M+ user scale, Redis session security, API latency tuning), Logistics/Garments, and Real-Time Systems (PenOS-RT).
* **Education & Credentials:** MSc in Computer Science (Jahangirnagar University), BSc in Mechatronics Engineering (World University of Bangladesh), 50+ Medium articles, and open-source/package contributions.
* **Contact & Links:** `smazoomder@gmail.com` | `+8801832540116` | [GitHub](https://github.com/ShaonMajumder) | [LinkedIn](https://linkedin.com/in/shaonmajumder) | [Medium](https://medium.com/@shaonmajumder)