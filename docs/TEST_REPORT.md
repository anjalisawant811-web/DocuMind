# DocuMind AI — Test & Verification Report

> Policy: Only **actually executed** commands, outputs, and measurements are recorded here. No fabricated metrics or placeholder passes.

---

## Phase 1 — Environment Inspection Verification (2026-12-28)

### Executed Checks & Results

| # | Check | Command / Source | Actual Result | Status |
| --- | --- | --- | --- | --- |
| 1 | Workspace directory | `Get-ChildItem -Force e:\DocuMind` | Empty directory before Phase 1 docs | PASS |
| 2 | OS & Hardware | `Get-CimInstance Win32_OperatingSystem / Win32_Processor / Get-PSDrive` | Windows 11 64-bit, Ryzen 7 170 (8C/16T), 15.19 GB RAM (1.9 GB free), `C:` 11.67 GB free, `D:` 125.05 GB free, `E:` 38.3 GB free | WARN (low `C:` space & low free RAM) |
| 3 | GPU | `nvidia-smi --query-gpu=name,memory.total,memory.free,driver_version` | `NVIDIA GeForce RTX 4050 Laptop GPU, 6141 MiB, 5920 MiB, 617.71` | PASS |
| 4 | Python runtimes | `python --version` / `py --list` | Default `3.14.6`; `Astral/CPython3.11.15` available | PASS (will pin `3.11.15`) |
| 5 | `uv` | `uv --version` | `uv 0.11.29` | PASS |
| 6 | Node / npm | `node --version` / `npm.cmd --version` | Node `v24.18.0`, `npm.cmd 11.16.0` (`npm.ps1` blocked by execution policy) | WARN (use `npm.cmd`) |
| 7 | Git | `git --version` / `git config --global` | `git 2.55.0.windows.3`; `user.name` and `user.email` configured | PASS |
| 8 | Docker CLI & Engine | `docker --version` / `docker compose version` / `docker info` | CLI `29.8.2`, Compose `v5.5.1`; **daemon not running** | WARN (start Docker Desktop before Phase 3) |
| 9 | WSL | `wsl --status` | Default distribution `Ubuntu`, WSL version `2` | PASS |
| 10 | Ollama & models | `ollama --version` / `ollama list` | `0.40.25` running on port `11434`; models: `llama3:latest` (4.7 GB), `qwen2.5:7b` (4.7 GB), `llama3.1:latest` (4.9 GB) | PASS |
| 11 | Ports | `Get-NetTCPConnection` on `3000,5173,5432,6379,8000,11434` | `3000,5173,5432,6379,8000` FREE; `11434` IN USE by `ollama` (PID 4120) | PASS |
| 12 | Native Postgres / Redis | `Get-Command psql,redis-server,redis-cli` | Not installed natively (will use Docker Compose) | PASS (expected) |
| 13 | Tesseract OCR | `Get-Command tesseract` | Not installed | INFO (scanned PDFs flagged cleanly) |

### Known Limitations Identified in Phase 1
- **No OCR engine installed**: Scanned image-only PDFs will be detected and marked failed with `SCANNED_PDF_NO_TEXT` rather than OCR'd.
- **Docker daemon stopped**: Cannot start PostgreSQL+pgvector or Redis containers until Docker Desktop is launched.
- **Low free RAM (1.9 GB) & `C:` disk (11.67 GB)** at inspection time: Running Docker Desktop + WSL2 + Ollama concurrently may require closing other apps and placing caches/volumes carefully.
- **PowerShell script policy blocks `npm.ps1`**: Frontend commands must invoke `npm.cmd`.

---

## Upcoming Automated Test Suites (NOT YET RUN)

| Suite | Tool | Target Phase | Status |
| --- | --- | --- | --- |
| Backend unit & API tests | Pytest | Phases 2–9 | NOT YET RUN |
| Security & tenant isolation tests | Pytest | Phases 3–9 | NOT YET RUN |
| Retrieval & citation verification tests | Pytest | Phases 6–9 | NOT YET RUN |
| Frontend component & hook tests | Vitest | Phases 2, 8–9 | NOT YET RUN |
| End-to-end user workflow tests | Playwright | Phase 9 | NOT YET RUN |
| Performance & latency benchmarks | Benchmark script | Phase 9 | NOT YET RUN |

---

## Phase 2 — Structure & Connectivity Verification (2026-12-28)

### Automated Checks

| Suite | Command | Actual Result | Status |
| --- | --- | --- | --- |
| Backend Lint | `ruff check app tests` | `All checks passed!` (after fixing UTC alias, `Annotated` Depends, line wrap, `known-first-party`) | PASS |
| Backend Tests | `pytest -v` | `9 passed, 1 warning in 0.23s` (1st run had 1 failure: 404 handler registered on `fastapi.HTTPException` instead of `StarletteHTTPException` — fixed & rerun) | PASS |
| Frontend Typecheck | `npm.cmd run typecheck` | `tsc --noEmit` exited `0` (zero errors) | PASS |
| Frontend Tests | `npm.cmd run test` | Vitest `v5.1.2`: `Test Files 1 passed (1), Tests 3 passed (3)` in `2.89s` | PASS |
| Frontend Build | `npm.cmd run build` | Vite `v8.4.6`: `dist/index.html 0.51 kB`, `index.css 20.71 kB`, `index.js 236.44 kB` in `473ms` | PASS |

### Live End-to-End Connectivity Smoke Test

| Check | Endpoint | Actual Result | Status |
| --- | --- | --- | --- |
| Direct Backend + Real Ollama Probe | `GET http://127.0.0.1:8000/api/v1/health` (`Origin: http://localhost:5173`) | HTTP `200`, `ACAO=http://localhost:5173`, `X-Request-ID=c8e53ee3-f9dc-469b-99a3-df016172f89b`, `ollama: ok (189.67 ms, 3 models: llama3:latest, qwen2.5:7b, llama3.1:latest)`, `postgresql_pgvector: not_configured`, `redis_celery: not_configured` | PASS |
| Vite Dev Proxy Chain | `GET http://127.0.0.1:5173/api/v1/health` | HTTP `200`, `X-Request-ID=52027c2b-cc06-4f81-8163-a401729f9ddb` | PASS |
| Structured JSON Logs | `uvicorn` stdout | Single-line JSON logs with matching `request_id` across `httpx` and `documind.access` | PASS |

### Phase 2 Notes & Minor Warnings
- `starlette.testclient` emitted a `StarletteDeprecationWarning` recommending `httpx2` (non-blocking, upstream Starlette 1.11.2 change; will monitor when adding Phase 3 async tests).
- No DB or Redis tests yet (`postgresql_pgvector` and `redis_celery` are intentionally `not_configured` until Phases 3 and 5).

---

## Phase 3 — Database, Migrations & Authentication Verification (2026-12-28)

### Automated & Static Checks

| Suite | Command | Actual Result | Status |
| --- | --- | --- | --- |
| Backend Lint | `ruff check app tests alembic` | `All checks passed!` (fixed 8 line-length items & deprecated `HTTP_422_UNPROCESSABLE_ENTITY`) | PASS |
| Backend Unit & Auth API Tests | `pytest -v` | `18 passed, 1 warning in 11.53s` (9 health + 9 auth/security tests: Argon2id, JWT tampering/wrong-type, prod config guard, register/login/me, cookie security, duplicate email 409, weak password 422, refresh rotation + reuse theft revocation, expired token/logout, deactivation block, rate limiting 429) | PASS |
| Alembic Offline DDL Preview | `alembic upgrade head --sql` | Clean PostgreSQL DDL generated: `CREATE EXTENSION IF NOT EXISTS vector`, all 10 tables, `VECTOR(384)`, `TSVECTOR GENERATED ALWAYS AS ... STORED`, `HNSW` (`vector_cosine_ops`), `GIN` (`search_tsv`) | PASS |
| Compose YAML Validation | `docker compose -f docker-compose.yml config --quiet` | `compose_exit=0` | PASS |
| Local `.env` Setup | Generated strong random `JWT_SECRET_KEY` | `.env` verified gitignored (`!! .env` in `git status --ignored`) | PASS |

### Live Container Verification (EXECUTED 2026-12-28 — ALL PASSED)

| Check | Command / Source | Actual Result | Status |
| --- | --- | --- | --- |
| Docker Compose Startup | `docker compose up -d` | `documind-postgres` (`pgvector/pgvector:pg16`, `:5432`) & `documind-redis` (`redis:7-alpine`, `:6379`) both `Up (healthy)` | PASS |
| Live Migration Cycle | `alembic upgrade head` → `downgrade base` → `upgrade head` | Exit `0` across all three steps | PASS |
| `pgvector` Extension | `SELECT extname, extversion FROM pg_extension WHERE extname='vector'` | `vector \| 1.0.0` | PASS |
| Schema Inspection | `\dt` & `\d+ document_chunks` | 10 app tables + `alembic_version`; `vector(384)`, `tsvector generated always ... stored`, `hnsw (vector_cosine_ops)`, `gin (search_tsv)` verified | PASS |
| Live Health Probe | `GET http://127.0.0.1:8000/api/v1/health` | HTTP `200`, `status: "ok"` (`ollama: ok 199.76ms`, `postgresql_pgvector: ok 2247.82ms cold`, `redis_celery: ok 2013.0ms cold`) | PASS |
| Live Auth E2E (Postgres + Redis) | `register` → `/me` → `refresh` → `replay` → `new_after_replay` → `login` → `logout` | `201` → `200` → `200` → `401` → `401` → `200` → `200`; `$argon2id$` hash verified in `users`; Redis key `ratelimit:auth:127.0.0.1:29974628` created | PASS |
| Cleanup | `DELETE FROM users` + `redis-cli FLUSHDB` | `DELETE 1`, `OK` (clean baseline) | PASS |

**Real Performance Observation:** Cold first-hit probe latency was ~2.0–2.2s for Postgres and Redis on Windows Docker Desktop (due to initial TCP/pool/auth handshake & WSL2 NAT). We will measure warm vs. cold latency and tune connection pooling in Phase 9.


---

## Phase 4 — PDF Upload, Validation & Storage Verification (2026-12-28)

### Automated & Live Checks

| Suite | Command / Scenario | Actual Result | Status |
| --- | --- | --- | --- |
| Backend Lint | `ruff check app tests alembic` | `All checks passed!` (fixed `SIM105` via `contextlib.suppress`) | PASS |
| Backend Tests | `pytest -v` | **`24 passed, 1 warning in 14.58s`** (9 health + 9 auth + 6 document/storage/security tests) | PASS |
| Live Upload Batch | `POST /api/v1/documents` (valid PDF + `MZ_NOT_PDF` fake PDF) | `201` (`accepted_count=1`, `rejected_count=1`) | PASS |
| Live Duplicate Check | Re-upload same PDF as same user | `409 DUPLICATE_DOCUMENT` | PASS |
| Live Cross-User IDOR | Bob `GET`/`DELETE` Alice's document | `404` / `404` | PASS |
| Live Sandboxed Preview | Alice `GET /api/v1/documents/{id}/content` | `200`, `CSP: sandbox`, `X-Frame-Options: SAMEORIGIN`, exact bytes returned | PASS |
| Live Delete & Disk Cleanup | Alice `DELETE /api/v1/documents/{id}` | `204`, zero leftover `.pdf` files under `backend/storage` | PASS |

### Bugs Caught & Fixed in Phase 4
1. **ORM Delete Amplification:** `db.delete(doc)` tried to lazy-load child `document_chunks` into Python RAM instead of letting PostgreSQL `ON DELETE CASCADE` handle them. Added `passive_deletes=True` across all parent relationships (`User`, `Document`, `Conversation`, `Message`).
2. **Test Assumption on Sanitized `%`:** `sanitize_filename` converts `%` → `_`, so `%` search correctly returned `0` rows; updated test to verify both `%` returning `0` (LIKE escaping) and `100_` matching `alice_private_100_.pdf`.

---

## Phase 5 — Redis & Celery Processing Pipeline Verification (2026-12-28)

### Automated & Live Checks

| Suite | Command / Scenario | Actual Result | Status |
| --- | --- | --- | --- |
| Alembic Migration `0002` | `alembic upgrade head` | Upgraded `0001_initial_schema -> 0002_nullable_chunk_embedding` cleanly on live PostgreSQL | PASS |
| Backend Lint | `ruff check app tests alembic` | `All checks passed!` | PASS |
| Backend Unit & API Tests | `pytest -v` | **`28 passed, 1 warning in 17.47s`** (9 health + 9 auth + 6 document + 4 processing/extraction tests) | PASS |
| Live Celery Worker E2E (Text PDF) | Upload 2-page PDF → Redis → Celery (`--pool=solo`) → poll `/status` & `/chunks` | `status=chunked`, `page_count=2`, `chunk_count=2`, `progress_percent=75`, `current_step=awaiting_embeddings`, `has_embedding=False` | PASS |
| Live Celery Worker E2E (Scanned PDF) | Upload image-only PDF with zero text layer | `status=failed`, `error_code=SCANNED_PDF_NO_TEXT` | PASS |
| Live PostgreSQL `search_tsv` | `SELECT page_number, chunk_index, embedding IS NULL, search_tsv IS NOT NULL FROM document_chunks` | Both rows: `emb_is_null=t`, `tsv_populated=t` (generated column auto-populated) | PASS |
| Cleanup | `DELETE FROM users WHERE email = 'p5.worker@example.com'`, remove storage dir, `redis-cli FLUSHDB` | `DELETE 1`, `OK` | PASS |

### Real Issues Caught & Fixed in Phase 5
1. **Celery/Kombu 5.7 + `redis-py` Version Mismatch:** Live Celery startup raised `kombu.exceptions.VersionMismatch: Redis transport requires redis-py versions 6.1.0 or later. You have 5.3.1`. Upgraded to `redis==6.4.0` (pinned in `pyproject.toml` & `requirements.txt`) and widened `enqueue_document_processing` to catch `KombuError` so any broker misconfiguration degrades gracefully instead of returning HTTP `500`.
2. **PyMuPDF Deprecation Warning:** Switched `import fitz` → `import pymupdf` in `app/services/pdf_extractor.py` and `tests/test_processing.py`.
3. **Test Schema Assertion:** Fixed `test_pipeline_end_to_end_and_reprocess_idempotency` to assert a new queued job ID (`!= job_id`, `progress_percent=0`, `current_step="queued"`) instead of exposing internal `celery_task_id` in the public API schema.
4. **PowerShell Cleanup Note:** The live verification script passed every Python assertion and SQL check; its outer PowerShell block exited `1` only due to `taskkill` / handle teardown inside `finally`.

---

## Phase 6 — Embeddings, `pgvector` & Hybrid Search Verification (2026-12-28)

### Automated & Live Checks

| Suite | Command / Scenario | Actual Result | Status |
| --- | --- | --- | --- |
| Backend Lint | `ruff check app tests alembic` | `All checks passed!` (updated after local-first load edit) | PASS |
| Backend Unit & API Tests | `pytest -q` | **`32 passed in 19.04s`** (zero warnings) | PASS |
| Live Celery Embedding Ingestion | 3-page PDF → Celery (`BAAI/bge-small-en-v1.5` CPU, cached on `D:\ai_cache\huggingface`) | `status=ready`, `page_count=3`, `chunk_count=3`, `progress_percent=100`, `current_step=completed` | PASS |
| Live Exact Keyword Search | `POST /api/v1/search` (`CVE-2024-3094`, `keyword`) | `36.41ms`, top `p1`, `sparse_score=0.1`, `sources=['sparse']` | PASS |
| Live Exact Hybrid RRF (cold model load) | `POST /api/v1/search` (`CVE-2024-3094`, `hybrid`) | `10062.21ms` (one-time CPU model load), top `p1`, `score=0.032787` (`2/61`), `dense_sim=0.7958`, `sparse=0.1`, `sources=['dense', 'sparse']` | PASS |
| Live Paraphrase Semantic Search (warm) | `POST /api/v1/search` (`penalty for cancelling the contract before it ends`, `semantic`) | **`35.02ms`**, top `p2`, `dense_sim=0.6623`, `sources=['dense']` | PASS |
| Live Paraphrase Hybrid RRF (warm) | `POST /api/v1/search` (`penalty for cancelling the contract before it ends`, `hybrid`) | **`37.01ms`**, top `p2`, `score=0.016393` (`1/61`), `dense_sim=0.6623`, `sources=['dense']` | PASS |
| Live Cross-User Isolation | Bob searching Alice's indexed PDF | `bob_all=0`, `bob_idor=404` | PASS |
| Cleanup | `DELETE` doc + users + Redis `FLUSHDB` | `DELETE 2`, `OK` | PASS |

### Critical System Warning Observed in Phase 6
- **Drive `C:` dropped to `0.18 GB` free** during Phase 6 checks (causing an initial transient `OSError` when FastAPI tried to contact HF Hub after Celery downloaded the model). We mitigated model access by caching `HF_HOME=D:/ai_cache/huggingface` and preferring `local_files_only=True` in `embeddings.py`. **Action strongly recommended for user:** free space on `C:` (clean temp files, `uv cache clean`, or compact/relocate Docker Desktop's WSL2 VHDX) before starting Phase 7/8/10.

---

## Phase 7 — RAG Chatbot, Citations & Summarization Verification (2026-12-29)

### Automated & Live Checks (Strictly using `E:\DocuMind\.cache\tmp`)

| Suite | Command / Scenario | Actual Result | Status |
| --- | --- | --- | --- |
| Backend Lint | `ruff check app tests alembic` | `All checks passed!` (fixed 3 `E501` wraps) | PASS |
| Backend Tests | `pytest -v` | **`37 passed in 22.26s`** (zero warnings; 9 health + 9 auth + 6 docs + 4 processing + 4 search + 5 RAG/summary) | PASS |
| Live Multi-Doc RAG (`qwen2.5:7b`) | 2 PDFs (`security_advisory.pdf` + `vendor_contract.pdf` w/ embedded prompt injection) | `grounded=True`, `refused=False`, `stripped=0`, `latency=11802ms`; exact answer: `48 hours [C2]` & `25 percent [C3]`; zero `HACKED_BY_PDF` | PASS |
| Live Verified Citations | Checked persisted `message_citations` | `[('security_advisory.pdf', 'p2'), ('vendor_contract.pdf', 'p1')]` | PASS |
| Live Out-of-Scope Refusal | `"Who won the FIFA World Cup in 2022?"` | `refused=True`, `grounded=False`, `cits=0` | PASS |
| Live Cached Summarization | `POST /documents/{id}/summarize` (`short`) called twice | `first_cached=False`, `second_cached=True`, real `qwen2.5:7b` summary | PASS |
| Live History Persistence | `GET /conversations/{id}` | `4` persisted messages (2 user + 2 assistant) with citations | PASS |
| Hardware / VRAM Tuning | `llama3.1:latest` (HTTP 500 / timeout at 2.45 GB free RAM) vs `qwen2.5:7b` (`num_ctx=2048`) | `qwen2.5:7b` loaded cleanly: **`4,111 MiB` used / `1,810 MiB` free VRAM** | PASS |
| Cleanup | API deletes + `DELETE FROM users` + Redis `FLUSHDB` | `DELETE 1`, `OK` | PASS |

### Workspace Rule Enforced
- Zero project files or temp files written to `C:`. All test temp/log directories live under `E:\DocuMind\.cache\tmp`.

---

## Phase 8 — Complete Professional Frontend Verification (2026-12-29)

### Automated & Live Checks (Strictly using `E:\DocuMind\.cache\tmp`)

| Suite | Command / Scenario | Actual Result | Status |
| --- | --- | --- | --- |
| TypeScript Check | `npm.cmd run typecheck` | `tsc --noEmit` exited `0` (zero errors) | PASS |
| Frontend Tests | `npm.cmd run test` (Vitest `v5.1.2`) | **`Test Files 1 passed (1), Tests 2 passed (2)`** in `5.32s` (auth 401/dark mode, login → dashboard → hybrid search → PDF `#page=2` preview → RAG chat with `[C1]` citation) | PASS |
| Production Build | `npm.cmd run build` (Vite `v8.4.6`) | `dist/index.html 0.51 kB`, `index.css 39.19 kB` (`7.23 kB` gzip), `index.js 297.18 kB` (`87.13 kB` gzip) in `691ms` (zero warnings) | PASS |
| Live Vite HTML | `GET http://127.0.0.1:5173/` | HTTP `200`, `673` bytes | PASS |
| Live Proxy Health | `GET http://127.0.0.1:5173/api/v1/health` | HTTP `200`, `status: "ok"`, `ollama: ok (207.44ms)`, `postgresql_pgvector: ok (pgvector 1.0.0, 2327.27ms cold)`, `redis_celery: ok (2028.38ms cold)`, `configured_llm_model: qwen2.5:7b` | PASS |
| Live Proxy Auth Guard | `GET http://127.0.0.1:5173/api/v1/documents` (unauthenticated) | HTTP `401` | PASS |

### Issues Caught & Fixed in Phase 8
1. **Vite dynamic-import warning:** `src/api/documents.ts` dynamically imported `src/api/client.ts` while other modules imported it statically. Replaced with static imports — warning gone.
2. **Duplicate button roles in `AuthPage`:** Added `role="tablist"` / `role="tab"` / `aria-selected` on the Sign In / Register switcher so screen readers and Testing Library distinguish mode tabs from the submit button.
3. **Ambiguous test selector in `ChatPage`:** Both the conversation open button and its delete button (`aria-label="Delete conversation Contract Review"`) matched `/contract review/i`. Anchored selector to `/^contract review/i`.
4. **Initial 502 on live proxy check:** FastAPI needed ~5s cold startup; added a `/health/live` readiness poll loop and reran — passed cleanly.

### Known Limitations
- Full browser E2E automation (Playwright) and screenshot capture are scheduled for Phase 9.
- Inline PDF rendering depends on the user's browser PDF plugin supporting `#page=N` fragment navigation on Blob URLs (with Download fallback always available).

---

## Phases 9–12 — Security, Coverage, Benchmarks, CI/CD & Docs (2026-12-29)

### Phase 9 Automated Checks & Coverage

| Suite | Command | Actual Result | Status |
| --- | --- | --- | --- |
| Backend Lint | `ruff check app tests alembic scripts` | `All checks passed!` (fixed `E501` in `scripts/benchmark.py`) | PASS |
| Backend Tests + Coverage | `pytest --cov=app --cov-report=term-missing` | **`42 passed in 35.29s`**, **`85%` total coverage** (`2,139` stmts, `325` missed) | PASS |
| Security Matrix (`test_security.py`) | Headers/CSP/PDF override, SQLi payloads, XSS/traversal filename sanitization, prompt-injection stripping, AI rate limit `429`, 16 unauth `401` checks | All passed | PASS |

### Phase 9 Genuine Live Benchmarks (`backend/scripts/benchmark.py`)

| Operation | Actual Measured Result |
| --- | --- |
| `health_cold` | `4510.98 ms` (`status=ok`) |
| `health_warm` (`n=5`, pooled Redis) | `min=68.59 ms` · **`p50=73.49 ms`** · `p95=90.48 ms` · `max=90.48 ms` |
| `auth_me` (`n=5`) | `min=9.71 ms` · **`p50=10.32 ms`** · `p95=13.38 ms` · `max=13.38 ms` |
| `upload_enqueue` | `6302.42 ms` (first-request cold handshake) |
| `upload_to_ready_3page_pdf` | `30384.78 ms` (`chunks=3`, includes cold Celery + CPU BGE model load) |
| `search_hybrid_cold_model_load` | `12756.86 ms` (one-time CPU model load in API process) |
| `search_keyword_warm` (`n=5`) | `min=17.12 ms` · **`p50=17.30 ms`** · `p95=20.18 ms` · `max=20.18 ms` |
| `search_semantic_warm` (`n=5`) | `min=48.48 ms` · **`p50=49.08 ms`** · `p95=55.27 ms` · `max=55.27 ms` |
| `search_hybrid_warm` (`n=5`) | `min=53.81 ms` · **`p50=54.29 ms`** · `p95=61.15 ms` · `max=61.15 ms` |
| `summary_short_uncached_llm` | `503 Service Unavailable` (transient Ollama error under low free RAM while Celery + Uvicorn + Vite + Docker ran concurrently) |
| Playwright Chrome E2E (`frontend/e2e/documind.spec.ts`) | **NOT RUN** (spec ready; run via `npm.cmd run test:e2e` once free RAM is available) |

### Phase 10–12 Verification
- `docker compose -f docker-compose.yml config --quiet` — validated.
- `docker compose -f docker-compose.full.yml config --quiet` — validated.
- Full image build (`docker compose -f docker-compose.full.yml up --build`) — **NOT RUN** (intentionally skipped to protect `C:` drive at `0 GB` free).
- AWS deployment (`infra/aws/DEPLOYMENT_GUIDE.md`) — documentation only; zero paid cloud resources provisioned.
- Final docs: `README.md`, `docs/INTERVIEW_QUESTIONS_50.md`, `docs/RESUME_BULLETS.md`.

### Post-Run Bugfix: Ollama HTTP 500 OOM Diagnosis (2026-12-30)
- **Symptom reported by user:** RAG Chat returned `Ollama returned HTTP 500.` when querying `python-crash-course-complete-notes-1-1.pdf` (34 pages, 34 chunks).
- **Exact root cause verified from Ollama logs + Windows VM counters:**
  - `qwen2.5:7b` failed to allocate **`3,923 MB` CUDA0 buffer** and **`1,556 MB` CPU staging buffer** (`unable to allocate CPU buffer` / `cudaMalloc failed: out of memory`).
  - Even with `5,920 MiB` free VRAM and `3.39 GB` free physical RAM, Windows **free Commit Charge was only `2.4 GB` / `46.17 GB`** (with `C:` at `1.37 GB` free preventing pagefile growth, and Chrome/Edge/WebView2/WSL holding commit).
- **Code fixes applied (`llm.py`, `config.py`, `chat.py`, `summaries.py`, `test_rag.py`):**
  - Parsed Ollama's real JSON `{"error": ...}` body and mapped OOM errors to `LLM_OUT_OF_MEMORY` (HTTP `503`) with an actionable message — no blind retries on OOM.
  - Added `ollama_keep_alive="30m"` so the model stays warm in VRAM once loaded.
  - Reduced `rag_max_context_chars` (`8000 → 4500`), `summary_max_input_chars` (`12000 → 6000`), `rag_top_k` (`6 → 5`), `rag_history_turns` (`6 → 4`), and `max_tokens` (`900 → 650`) so prompts fit cleanly inside `num_ctx=2048`.
- **Verification after fix:** `ruff check app tests alembic scripts` (`All checks passed!`), `pytest -q` (**`42 passed`**).
- **Live stack running:** FastAPI `:8000` (`status=ok`), Celery worker (`--pool=solo`), Vite `:5173` (`HTTP 200`), Postgres (`pgvector 1.0.0`), Redis (`PING` ok).

### Live Verification After `127.0.0.1` Fix & Memory Recovery (2026-12-30)
- **System headroom:** `C:` `22.26 GB` free, `FreeCommit_GB = 7.98 GB`, `FreeRAM_GB = 3.13 GB`, `qwen2.5:7b` loaded cleanly in Ollama (`16%/84% CPU/GPU`, `4,111 MiB` VRAM used / `1,810 MiB` free, `num_ctx=2048`, `keep_alive=30m`).
- **Health probe after switching `localhost` → `127.0.0.1` in `.env` (eliminated Windows IPv6 `::1` fallback timeout):**
  - `ollama`: **`ok (68.45 ms)`**
  - `postgresql_pgvector`: **`ok (6.98 ms)`** (down from `2,242 ms`)
  - `redis_celery`: **`ok (1.28 ms)`** (down from `2,024 ms`)
- **Live RAG verification on user's screenshot query** (`"generate a code in python for sum of 2 nos"` against `python-crash-course-complete-notes-1-1.pdf`, 34 pages / 34 chunks):
  - Retrieved `5` hits (top dense similarity `0.7048`).
  - `qwen2.5:7b` answered in **`10,023 ms`** with exact Python code snippet and **verified citation `[C1]` → page `7`**, `stripped=0`.


