# DocuMind AI

> Upload your PDFs and chat with them privately using local AI — get accurate answers with clickable page citations, summaries, and smart search.

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.169-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](https://react.dev/)
[![TypeScript](https://img.shields.io/badge/TypeScript-Strict-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL_16-pgvector-4169E1?logo=postgresql&logoColor=white)](https://github.com/pgvector/pgvector)
[![Redis](https://img.shields.io/badge/Redis-7-DC382D?logo=redis&logoColor=white)](https://redis.io/)
[![Ollama](https://img.shields.io/badge/Ollama-Local_LLM-000000)](https://ollama.com/)
[![Tests](https://img.shields.io/badge/Pytest-42_passed_|_85%25_cov-2EA44F)](docs/TEST_REPORT.md)
[![License](https://img.shields.io/badge/License-MIT-green)](#license)

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [API Endpoints](#api-endpoints)
- [Measured Performance](#measured-performance)
- [Quick Start](#quick-start)
- [Troubleshooting & Tips](#troubleshooting--tips)
- [Testing & Quality Checks](#testing--quality-checks)
- [Security Highlights](#security-highlights)
- [Known Limitations](#known-limitations)
- [Documentation & Interview Prep](#documentation--interview-prep)
- [License](#license)

---

## Overview

**DocuMind AI** is a full-stack, privacy-first **document intelligence platform** that runs 100% locally with free, open-source tools. Your PDFs never leave your machine.

Instead of uploading sensitive notes, contracts, or research papers to third-party APIs, you can register an account, upload multiple PDFs, let the background worker extract and index them automatically, search by **exact keywords or meaning**, generate **cached summaries**, and ask questions across **one or many documents** — with every answer backed by **verified, clickable page citations**.

---

## Key Features

- **Accounts & Strict Isolation** — Register, sign in, and stay signed in safely with Argon2id password hashing, short-lived in-memory JWTs, rotating `HttpOnly` refresh cookies (hashed in PostgreSQL), and per-user data isolation.
- **Multi-PDF Upload, Preview & Management** — Drag-and-drop multiple PDFs with live progress tracking, filename search, status filters, duplicate detection (per-user SHA-256), sandboxed PDF preview drawer (`#page=N`), and cascading delete (DB + disk).
- **Background Processing Pipeline** — Redis + Celery handles extraction, scanned/corrupted/encrypted PDF detection, page-preserving chunking, and 384-dim CPU embeddings without blocking the API.
- **Hybrid Search (Keyword + Meaning)** — Combines `pgvector` HNSW cosine similarity and PostgreSQL generated `tsvector` GIN full-text search using **Reciprocal Rank Fusion (RRF, `k = 60`)**. Switch between `Hybrid`, `Semantic`, and `Keyword` modes anytime.
- **Grounded RAG Chat & Citations** — Single-document and multi-document persistent conversations with local Ollama (`qwen2.5:7b` by default). Unsupported questions are honestly refused, hallucinated citation markers are stripped programmatically, and clicking any `[C1]` citation jumps straight to that exact PDF page.
- **Cached Document Summaries** — Generate `short`, `detailed`, or `key_points` summaries once, cached in PostgreSQL with one-click refresh.
- **Responsive Light & Dark UI** — Clean React + TypeScript + Tailwind CSS dashboard with mobile navigation, loading/empty/error states, and real-time status polling.
- **DevOps & Cloud-Ready** — Multi-stage Dockerfiles, Nginx reverse proxy, full-stack Compose, GitHub Actions CI, and an AWS production deployment guide.

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | React 19, TypeScript, Tailwind CSS v4, Vite 8, Lucide Icons |
| **Backend** | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic |
| **Database & Search** | PostgreSQL 16, `pgvector` (`HNSW`), PostgreSQL `tsvector` (`GIN`), RRF |
| **Background Queue** | Redis 7, Celery 5.7 (JSON-only serialization, `acks_late`, retries) |
| **PDF & AI** | PyMuPDF (`pymupdf`), Sentence Transformers (`BAAI/bge-small-en-v1.5`, CPU), Ollama (`qwen2.5:7b`, GPU) |
| **Testing & Linting** | Pytest + `pytest-cov`, Ruff, Vitest + React Testing Library, Playwright (E2E spec) |
| **DevOps & Cloud** | Docker, Docker Compose, Nginx, GitHub Actions CI, AWS Blueprint (ECS / RDS / ElastiCache / S3 / CloudWatch) |

---

## Architecture

```mermaid
flowchart LR
    U["User Browser"] --> FE["React + TS + Tailwind (Vite / Nginx)"]
    FE -->|"/api/v1/*"| API["FastAPI Backend"]

    API --> PG[("PostgreSQL 16 + pgvector + FTS")]
    API --> REDIS[("Redis 7")]
    API --> STORE[("Local Storage / AWS S3")]
    API --> OLLAMA["Ollama Local LLM (qwen2.5:7b)"]

    REDIS --> WORKER["Celery Worker"]
    WORKER --> STORE
    WORKER --> PYMU["PyMuPDF + Chunker + BGE-small (CPU)"]
    WORKER --> PG
```

### How It Works

1. **Upload:** FastAPI verifies the file's filename, `.pdf` extension, MIME type, size limit, `%PDF-` magic bytes, and per-user SHA-256 hash, saves it under a UUID key, inserts a `pending` record, and pushes a job to Redis.
2. **Process:** Celery pulls the job, extracts text page-by-page with PyMuPDF (flagging scanned, empty, encrypted, or corrupted PDFs), chunks within each page with overlap, generates normalized 384-dim embeddings on CPU, and stores chunks + vectors in PostgreSQL (`status = ready`).
3. **Search & Chat:** Queries embed on CPU, run dense cosine (`HNSW`) + sparse full-text (`GIN`) retrieval, fuse rankings via RRF, check an evidence threshold (honest refusal if irrelevant), wrap chunks in untrusted-data delimiters, call Ollama, verify every returned `[Cn]` citation against retrieved chunks, and save the conversation with real page-level citations.

For sequence diagrams, ER schema, RRF math, and threat modeling, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Project Structure

```text
DocuMind/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # auth, documents, search, chat, summaries, health
│   │   ├── core/            # config, security, rate_limit, logging, middleware, exceptions
│   │   ├── db/              # SQLAlchemy base, engine/session pool, live probes
│   │   ├── models/          # User, RefreshToken, Document, Chunk, Job, Summary, Conversation, Message, Citation
│   │   ├── schemas/         # Pydantic v2 request/response contracts
│   │   ├── services/        # storage, pdf_validation, pdf_extractor, chunker, embeddings, retrieval, llm, rag
│   │   ├── workers/         # Celery app & idempotent document ingestion task
│   │   └── main.py          # FastAPI app factory
│   ├── alembic/             # Database migrations (0001_initial_schema, 0002_nullable_chunk_embedding)
│   ├── scripts/             # benchmark.py (genuine cold/warm latency measurements)
│   ├── tests/               # Pytest unit, API, RAG, and security suites (42 tests)
│   ├── Dockerfile
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/             # Typed fetch client (in-memory JWT + single-flight refresh)
│   │   ├── components/      # PdfPreviewDrawer, StatusBadge, ThemeToggle
│   │   ├── context/         # AuthContext, ThemeContext
│   │   ├── pages/           # AuthPage, DashboardPage, DocumentsPage, SearchPage, ChatPage
│   │   └── types/           # Shared TypeScript API interfaces
│   ├── e2e/                 # Playwright E2E spec + fixture
│   ├── Dockerfile
│   └── nginx.conf
├── docs/                    # Architecture, Progress, Learning Log, Test Report, Resume & 50 Q&A
├── infra/aws/               # AWS deployment & monitoring guide (design only — no paid resources)
├── .github/workflows/ci.yml # GitHub Actions CI pipeline
├── docker-compose.yml       # Local PostgreSQL (pgvector) + Redis
└── docker-compose.full.yml  # Full-stack Compose (Postgres, Redis, API, Worker, Nginx Frontend)
```

---

## API Endpoints

Interactive Swagger documentation is available at `http://127.0.0.1:8000/docs` in development mode.

| Group | Method & Path | Description |
| --- | --- | --- |
| **Health** | `GET /api/v1/health/live` · `GET /api/v1/health` | Liveness and live Ollama / Postgres / Redis probes |
| **Auth** | `POST /api/v1/auth/register` · `login` · `refresh` · `logout` · `GET /me` | Argon2id auth, rotating `HttpOnly` refresh cookie, profile |
| **Documents** | `POST /api/v1/documents` · `GET /documents` · `GET /documents/{id}` · `DELETE /documents/{id}` | Multi-PDF upload, search/filter, metadata, cascading delete |
| **Preview & Jobs** | `GET /documents/{id}/content` · `/status` · `/chunks` · `POST /reprocess` | Sandboxed PDF stream, progress polling, page-attributed chunks, retry |
| **Search** | `POST /api/v1/search` | Hybrid (RRF), semantic, or keyword search scoped to current user |
| **RAG Chat** | `POST/GET/DELETE /api/v1/conversations` · `GET /{id}` · `POST /{id}/messages` | Single/multi-doc conversations, history, verified page citations |
| **Summaries** | `GET /documents/{id}/summaries` · `POST /documents/{id}/summarize` | Cached `short`, `detailed`, or `key_points` summaries |

---

## Measured Performance

Genuine measurements collected on Windows 11 (Ryzen 7 170, RTX 4050 Laptop 6 GB VRAM, 16 GB RAM) via [`backend/scripts/benchmark.py`](backend/scripts/benchmark.py) and live probes — no fabricated numbers:

| Operation | Measured Result |
| --- | --- |
| `postgresql_pgvector` health probe (`127.0.0.1`) | **`6.98 ms`** |
| `redis_celery` health probe (`127.0.0.1`) | **`1.28 ms`** |
| `ollama` health probe (`127.0.0.1`) | **`68.45 ms`** |
| `GET /api/v1/auth/me` (`n = 5`) | **`p50 = 10.32 ms`** · `p95 = 13.38 ms` |
| `POST /api/v1/search` — keyword (`n = 5`, warm) | **`p50 = 17.30 ms`** · `p95 = 20.18 ms` |
| `POST /api/v1/search` — semantic (`n = 5`, warm) | **`p50 = 49.08 ms`** · `p95 = 55.27 ms` |
| `POST /api/v1/search` — hybrid RRF (`n = 5`, warm) | **`p50 = 54.29 ms`** · `p95 = 61.15 ms` |
| Grounded RAG Q&A (`qwen2.5:7b`, `num_ctx=2048`, warm GPU) | **`10.0 s – 11.8 s`** (with verified page citations) |

Full logs, cold vs. warm timings, and coverage tables live in [docs/TEST_REPORT.md](docs/TEST_REPORT.md).

---

## Quick Start

### Prerequisites

- **Docker Desktop** (for PostgreSQL 16 + `pgvector` and Redis 7)
- **Python 3.11** and [`uv`](https://docs.astral.sh/uv/)
- **Node.js 22+** *(on Windows PowerShell where `npm.ps1` is blocked, use `npm.cmd`)*
- **Ollama** with a pulled model:
  ```powershell
  ollama pull qwen2.5:7b
  ```

### 1. Configure Environment & Start Databases

```powershell
Copy-Item .env.example .env
# Generate a strong JWT secret and paste it into JWT_SECRET_KEY in .env:
python -c "import secrets; print(secrets.token_urlsafe(48))"
# Make sure POSTGRES_PASSWORD in docker-compose matches DATABASE_URL in .env

docker compose up -d
```

### 2. Start Backend API (Terminal 1)

```powershell
cd backend
uv venv .venv --python 3.11
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

### 3. Start Celery Worker (Terminal 2)

```powershell
cd backend
# Windows requires --pool=solo; Linux / Docker uses the default prefork pool
.venv\Scripts\celery.exe -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info
```

### 4. Start Frontend (Terminal 3)

```powershell
cd frontend
npm.cmd install
npm.cmd run dev
```

Open **`http://127.0.0.1:5173`** (Vite proxies `/api` to `http://127.0.0.1:8000`).  
Optional full-stack Docker Compose: `docker compose -f docker-compose.full.yml up --build` → **`http://127.0.0.1:8080`**.

---

## Troubleshooting & Tips

- **Slow Postgres/Redis probes on Windows:** Always use `127.0.0.1` instead of `localhost` in `DATABASE_URL` and `REDIS_URL` to avoid a ~2-second IPv6 (`::1`) fallback timeout.
- **Ollama HTTP 500 / Out of Memory on 6 GB VRAM laptops:** Set `OLLAMA_MODEL=qwen2.5:7b` and `OLLAMA_NUM_CTX=2048` in `.env`, and close memory-heavy browser tabs to keep enough Windows commit charge free. For smaller machines, use `qwen2.5:3b` or `qwen2.5:1.5b`.
- **Save `C:` drive space:** Set `HF_HOME=D:/ai_cache/huggingface` in `.env` to store the `BAAI/bge-small-en-v1.5` embedding model (~130 MB) off `C:`.
- **Scanned PDFs:** Image-only PDFs without embedded text are intentionally marked `failed` (`SCANNED_PDF_NO_TEXT`) instead of silently indexing empty chunks.

---

## Testing & Quality Checks

```powershell
# Backend lint + tests + coverage
cd backend
.venv\Scripts\ruff.exe check app tests alembic scripts
.venv\Scripts\pytest.exe --cov=app --cov-report=term-missing

# Frontend typecheck + Vitest + production build
cd frontend
npm.cmd run typecheck
npm.cmd run test
npm.cmd run build

# End-to-end Playwright test (requires live stack + Chrome)
npm.cmd run test:e2e
```

Current verified status:
- **Backend:** `42 passed`, **`85%` line coverage**, Ruff clean
- **Frontend:** `tsc --noEmit` clean, Vitest `2/2` passed, Vite production build clean

---

## Security Highlights

- **Argon2id** password hashing + dummy-hash timing equalization on `/login`
- **In-memory JWT access tokens** + **rotating `HttpOnly; SameSite=Lax` refresh cookies** (SHA-256 hashed in DB) with reuse-attack revocation of all user sessions
- **Strict multi-tenant isolation:** every query filters by authenticated `user_id` and returns `404` on foreign IDs to prevent IDOR enumeration
- **Upload & preview hardening:** bounded read (`max_bytes + 1`), magic-byte `%PDF-` check, sanitized filenames, UUID storage keys, path-traversal guard, `Content-Security-Policy: sandbox`, `X-Content-Type-Options: nosniff`
- **API hardening:** strict JSON CSP (`default-src 'none'`), explicit CORS allowlist, Redis rate limiting (IP-scoped for auth, user-scoped for AI/search), parameterized SQLAlchemy queries, escaped `ILIKE` wildcards
- **Prompt-injection defense:** delimiter stripping (`</retrieved_context>`, `<system>`, `<document_data>`), untrusted-data system framing, zero LLM tool access, programmatic `[Cn]` citation verification, and XSS-safe plain React text rendering

---

## Known Limitations

- **No OCR engine yet** — scanned image-only PDFs are detected and rejected cleanly with `SCANNED_PDF_NO_TEXT`.
- **Playwright E2E spec ready** — `frontend/e2e/documind.spec.ts` is written and configured for Chrome, but has not yet been executed green against a live run.
- **Full Docker image build not yet executed** — both `docker-compose.yml` and `docker-compose.full.yml` pass `docker compose config` validation; full image builds were skipped locally to conserve `C:` drive space.
- **AWS deployment is blueprint-only** — zero paid cloud resources are provisioned.

---

## Documentation & Interview Prep

| Document | Purpose |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System diagram, data-flow sequences, ER diagram, RRF math, threat model |
| [docs/PROJECT_PROGRESS.md](docs/PROJECT_PROGRESS.md) | 12-phase completion tracker & remaining limitations |
| [docs/LEARNING_LOG.md](docs/LEARNING_LOG.md) | Engineering concepts, trade-offs, and exercises per phase |
| [docs/TEST_REPORT.md](docs/TEST_REPORT.md) | Genuine test outputs, coverage, and live benchmarks |
| [infra/aws/DEPLOYMENT_GUIDE.md](infra/aws/DEPLOYMENT_GUIDE.md) | Production AWS architecture, OIDC CI/CD, and CloudWatch alarms |
| [docs/INTERVIEW_QUESTIONS_50.md](docs/INTERVIEW_QUESTIONS_50.md) | 50 tailored technical interview Q&As |
| [docs/RESUME_BULLETS.md](docs/RESUME_BULLETS.md) | ATS-friendly resume entry, keywords, and 60-second pitch |

---

## License

This project is released under the **MIT License**.
"# DocuMind" 
