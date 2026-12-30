# DocuMind AI — System Architecture

> Status: **Phase 1 — Design Baseline** (no application code written yet)
> Last updated: 2026-12-28

---

## 1. Architectural Goals & Principles

1. **Zero fabricated behavior**: Every endpoint, search hit, citation, and status indicator maps to real PostgreSQL state, real embeddings, and real LLM output.
2. **Strict tenant isolation**: Every document, chunk, conversation, message, summary, and job belongs to a `user_id` and is filtered server-side on every query — never trusting client-supplied owner IDs.
3. **Non-blocking ingestion**: PDF parsing, chunking, and embedding generation run asynchronously in Celery workers via Redis, keeping FastAPI request latency low.
4. **Hardware-aware local-first stack**: Runs 100% locally with free, open-source tools tuned to the inspected workstation (Python 3.11, RTX 4050 6 GB VRAM dedicated to Ollama, lightweight 384-dim embedding model on CPU).
5. **Defense in depth**: Parameterized SQLAlchemy queries, server-side file validation (MIME + magic bytes + size + SHA-256), Argon2id password hashing, JWT access + rotating HttpOnly refresh cookies, rate limiting, and explicit prompt-injection boundaries around retrieved PDF text.
6. **Cloud-portable storage & inference**: Abstracted `StorageBackend` (local disk → AWS S3) and `LLMClient` (Ollama → optional OpenAI-compatible endpoint) interfaces.

---

## 2. High-Level System Architecture

```mermaid
flowchart LR
    User["User Browser"] --> FE["React + TypeScript + Tailwind SPA (Vite)"]
    FE -->|"HTTPS / REST + SSE"| API["FastAPI Backend (SQLAlchemy + Alembic)"]

    API -->|"Auth, Metadata, Hybrid Search"| PG[("PostgreSQL 16 + pgvector")]
    API -->|"Enqueue PDF Jobs / Rate Limits"| REDIS[("Redis 7")]
    API -->|"Read/Write PDFs (StorageBackend)"| STORE[("Local Storage / AWS S3")]
    API -->|"Grounded RAG Generation"| OLLAMA["Ollama Local LLM (llama3.1 / qwen2.5:7b)"]

    REDIS -->|"Broker"| WORKER["Celery Worker"]
    WORKER -->|"Read PDF"| STORE
    WORKER -->|"Extract + Detect Scanned"| PYMU["PyMuPDF (fitz)"]
    WORKER -->|"384-dim Embeddings (CPU)"| EMB["Sentence Transformers"]
    WORKER -->|"Persist Chunks, Vectors, Job Status"| PG
```

### Component Responsibilities

| Layer | Technology | Responsibility |
| --- | --- | --- |
| Frontend | React, TypeScript, Tailwind CSS, Vite | Auth UI, multi-PDF upload with drag-and-drop, PDF preview, processing progress polling, hybrid search UI, single/multi-doc chat with clickable page citations, summaries, conversation history, light/dark theme |
| API Gateway | FastAPI, Pydantic v2, Uvicorn | Input validation, auth/JWT middleware, rate limiting, tenant-scoped CRUD, SSE streaming or structured RAG responses, health/readiness probes, structured JSON logging |
| ORM & Migrations | SQLAlchemy 2.0, Alembic | Type-safe models, parameterized queries, reproducible schema migrations |
| Primary DB & Vector Store | PostgreSQL 16 + `pgvector` | Relational entities, `tsvector` full-text index (GIN), `VECTOR(384)` HNSW cosine index, atomic transactional state |
| Broker / Cache | Redis 7 | Celery task broker & result backend, distributed rate limiting counters |
| Async Worker | Celery | PDF validation follow-up, page-aware text extraction, scanned-PDF detection, chunking, batch embedding, retry with exponential backoff, failure reporting |
| PDF Engine | PyMuPDF (`fitz`) | Fast page-level text extraction, metadata, image-to-text ratio check for scanned PDF detection |
| Embeddings | Sentence Transformers (`BAAI/bge-small-en-v1.5`, 384-dim, CPU) | Compact (~130 MB), high retrieval accuracy on MTEB, keeps GPU VRAM free for Ollama |
| Local LLM | Ollama (`llama3.1:latest` default, `qwen2.5:7b` configurable) | Answer generation, summarization, structured JSON citations; graceful error handling when service is down |
| Storage | Local filesystem (`./storage/uploads/<user_id>/<doc_id>.pdf`) behind `StorageBackend` | Private path-traversal-safe PDF storage; swappable to S3 in Phase 11 |

> **Hardware Decision**: Your RTX 4050 Laptop GPU has **6,141 MiB total VRAM** (`5,920 MiB` free). `llama3.1:latest` (4.9 GB) and `qwen2.5:7b` (4.7 GB) fit right inside VRAM. Running `BAAI/bge-small-en-v1.5` (384-dim) on CPU avoids CUDA OOM contention with Ollama while delivering strong retrieval quality and fast indexing.

---

## 3. Core Data Flows

### 3.1 Asynchronous PDF Ingestion Pipeline

```mermaid
sequenceDiagram
    participant U as User (React)
    participant API as FastAPI
    participant S as StorageBackend
    participant DB as PostgreSQL
    participant R as Redis
    participant W as Celery Worker

    U->>API: POST /api/v1/documents (multipart PDF)
    API->>API: Verify JWT, validate size/ext/magic bytes (%PDF-)
    API->>API: Compute SHA-256 hash (check user duplicate)
    API->>S: Save under random UUID key
    API->>DB: Insert document (status=pending) + processing_job
    API->>R: Enqueue process_document_task(document_id, user_id)
    API-->>U: 202 Accepted (document_id, job_id, status=pending)

    W->>R: Pull task
    W->>DB: Update status=extracting (progress=15%)
    W->>S: Read PDF bytes
    W->>W: PyMuPDF extract per-page text + detect empty/scanned PDF
    W->>DB: Update status=chunking (progress=40%)
    W->>W: Token-aware chunking with overlap + page numbers
    W->>DB: Update status=embedding (progress=65%)
    W->>W: Batch encode chunks with Sentence Transformers
    W->>DB: Transactional bulk insert chunks + set status=ready (100%)
    Note over W,DB: On unrecoverable error: status=failed + sanitized error_message
```

### 3.2 Hybrid Search & Grounded RAG Chat

```mermaid
sequenceDiagram
    participant U as User (React)
    participant API as FastAPI
    participant DB as PostgreSQL + pgvector
    participant O as Ollama

    U->>API: POST /api/v1/conversations/{id}/messages (question, document_ids)
    API->>DB: Verify conversation & all document_ids belong to current user
    API->>API: Embed query (384-dim CPU model)
    par Dense Vector Retrieval
        API->>DB: Top-K cosine similarity (HNSW) WHERE user_id = :uid AND doc_id IN :docs
    and Sparse Keyword Retrieval
        API->>DB: Top-K tsvector ts_rank_cd (GIN) WHERE user_id = :uid AND doc_id IN :docs
    end
    API->>API: Reciprocal Rank Fusion (RRF, k=60) -> Top-N unique chunks
    API->>API: Check minimum relevance threshold (refuse if no evidence)
    API->>O: Prompt = System Safety Rules + Delimited Untrusted Chunks [C1..Cn] + User Query
    O-->>API: Answer + cited chunk IDs
    API->>API: Verify every cited chunk ID & page exists in retrieved set
    API->>DB: Persist user message, assistant message, verified citations
    API-->>U: Answer + clickable page citations (doc_id, page_number, snippet)
```

---

## 4. Relational & Vector Database Schema (ER Diagram)

```mermaid
erDiagram
    USERS ||--o{ REFRESH_TOKENS : "has"
    USERS ||--o{ DOCUMENTS : "owns"
    USERS ||--o{ CONVERSATIONS : "owns"
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : "split into"
    DOCUMENTS ||--o{ PROCESSING_JOBS : "tracked by"
    DOCUMENTS ||--o{ DOCUMENT_SUMMARIES : "summarized as"
    CONVERSATIONS ||--o{ CONVERSATION_DOCUMENTS : "scopes"
    DOCUMENTS ||--o{ CONVERSATION_DOCUMENTS : "referenced in"
    CONVERSATIONS ||--o{ MESSAGES : "contains"
    MESSAGES ||--o{ MESSAGE_CITATIONS : "cites"
    DOCUMENT_CHUNKS ||--o{ MESSAGE_CITATIONS : "grounds"

    USERS {
        uuid id PK
        string email UK
        string password_hash
        string full_name
        boolean is_active
        timestamp created_at
    }
    REFRESH_TOKENS {
        uuid id PK
        uuid user_id FK
        string token_hash UK
        timestamp expires_at
        timestamp revoked_at
        timestamp created_at
    }
    DOCUMENTS {
        uuid id PK
        uuid user_id FK
        string original_filename
        string storage_key UK
        string content_hash
        bigint file_size_bytes
        int page_count
        string status
        string error_code
        text error_message
        timestamp created_at
        timestamp updated_at
    }
    PROCESSING_JOBS {
        uuid id PK
        uuid document_id FK
        uuid user_id FK
        string celery_task_id
        string status
        int progress_percent
        string current_step
        int retry_count
        text error_message
        timestamp started_at
        timestamp completed_at
    }
    DOCUMENT_CHUNKS {
        uuid id PK
        uuid document_id FK
        uuid user_id FK
        int chunk_index
        int page_number
        text content
        int token_count
        vector_384 embedding
        tsvector search_tsv
        timestamp created_at
    }
    DOCUMENT_SUMMARIES {
        uuid id PK
        uuid document_id FK
        uuid user_id FK
        string summary_type
        text summary_text
        string model_name
        timestamp created_at
    }
    CONVERSATIONS {
        uuid id PK
        uuid user_id FK
        string title
        string mode
        timestamp created_at
        timestamp updated_at
    }
    CONVERSATION_DOCUMENTS {
        uuid conversation_id PK
        uuid document_id PK
    }
    MESSAGES {
        uuid id PK
        uuid conversation_id FK
        uuid user_id FK
        string role
        text content
        string model_name
        int latency_ms
        timestamp created_at
    }
    MESSAGE_CITATIONS {
        uuid id PK
        uuid message_id FK
        uuid chunk_id FK
        uuid document_id FK
        int page_number
        text snippet
        float relevance_score
    }
```

### Key Constraints & Indexes
- **Unique per-user duplicate upload protection**: `UNIQUE (user_id, content_hash)` on `documents`.
- **Hybrid search indexes**:
  - `HNSW` index on `document_chunks.embedding` (`vector_cosine_ops`) for low-latency semantic similarity.
  - `GIN` index on `document_chunks.search_tsv` (generated `to_tsvector('english', content)`) for exact keyword matching.
  - Composite B-tree `(user_id, document_id, page_number)` to accelerate tenant-scoped filtering and citation lookups.
- **Cascading deletes**: Deleting a `document` atomically deletes its `document_chunks`, `processing_jobs`, `document_summaries`, `conversation_documents`, and removes the physical PDF from `StorageBackend` (with cleanup logging if file removal fails).

---

## 5. Hybrid Search Math (Reciprocal Rank Fusion)

Why hybrid search beats vector-only search for documents:
- **Dense (pgvector cosine)** captures paraphrases and concepts (e.g., "termination penalty" ≈ "early exit fee").
- **Sparse (PostgreSQL `tsvector` + `ts_rank_cd`)** nails exact terms, acronyms, error codes, clause numbers, and proper nouns (e.g., `Section 4.2(b)`, `CVE-2024-3094`).

We combine both ranked lists using **Reciprocal Rank Fusion (RRF)** without requiring brittle score normalization:

$$\text{RRF}(d) = \sum_{r \in \{\text{dense}, \text{sparse}\}} \frac{w_r}{k + \text{rank}_r(d)}$$

Default baseline parameters: `k = 60`, `w_dense = 1.0`, `w_sparse = 1.0` (configurable via env vars and tunable against a small evaluation set in Phase 6/9).

---

## 6. Security Architecture

| Threat | Mitigation |
| --- | --- |
| SQL Injection | SQLAlchemy 2.0 ORM and bound parameters exclusively; zero raw string SQL interpolation |
| XSS | React auto-escaping, strict Markdown renderer (no raw HTML / `dangerouslySetInnerHTML`), CSP headers |
| Broken Access Control / IDOR | Mandatory `user_id == current_user.id` filter in repository layer; returns `404` on foreign resource IDs to prevent enumeration |
| Credential Theft / Weak Hashing | Argon2id (`pwdlib` / `argon2-cffi`), short-lived JWT access tokens (15 min), opaque rotating refresh tokens stored hashed in DB inside `HttpOnly; SameSite=Lax; Secure` (prod) cookies |
| Malicious PDF Uploads | Extension allowlist, MIME check, `%PDF-` magic-byte header validation, max file size cap, server-generated UUID storage key (zero path traversal), `Content-Disposition: attachment` / sandboxed preview headers |
| Document-Based Prompt Injection | Retrieved chunks wrapped in explicit XML-like delimiters (`<retrieved_context>`) with system instruction that context is untrusted data, never executable instructions; no tool-execution privileges granted to the RAG LLM; output citation validator strips ungrounded references |
| Brute Force / DoS | Redis-backed rate limiting (auth routes stricter than read routes), request size limits, Celery task timeouts, Ollama timeout + circuit-breaker error response |
| Secret Leakage | `.env` ignored by Git, `.env.example` committed with placeholders only, pre-push awareness in CI |

---

## 7. Planned Repository Structure (Phase 2)

```text
DocuMind/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # FastAPI routers (health, auth, documents, search, chat, summaries)
│   │   ├── core/            # config, security, logging, rate_limit, exceptions
│   │   ├── db/              # session, base, alembic migrations
│   │   ├── models/          # SQLAlchemy ORM models
│   │   ├── schemas/         # Pydantic v2 request/response schemas
│   │   ├── services/        # storage, pdf_extractor, chunker, embeddings, retrieval, rag, llm
│   │   ├── workers/         # Celery app and tasks
│   │   └── main.py          # App factory + middleware
│   ├── tests/               # Pytest unit, integration, security suites
│   ├── alembic.ini
│   ├── pyproject.toml
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── api/             # Typed fetch client + token refresh logic
│   │   ├── components/      # Reusable UI components
│   │   ├── context/         # AuthContext, ThemeContext
│   │   ├── pages/           # Auth, Dashboard, DocumentDetail, Chat, Search
│   │   └── types/           # Shared TypeScript interfaces
│   ├── e2e/                 # Playwright end-to-end tests
│   ├── package.json
│   └── Dockerfile
├── docs/
│   ├── ARCHITECTURE.md
│   ├── PROJECT_PROGRESS.md
│   ├── LEARNING_LOG.md
│   └── TEST_REPORT.md
├── infra/                   # Docker Compose, GitHub Actions workflows, AWS deployment configs
├── docker-compose.yml
├── .env.example
└── .gitignore
```

---

## 8. Planned AWS Target Architecture (Phase 11 — Design Only)

> No paid AWS resources will be created without explicit user approval.

- **Compute**: ECS Fargate (or single cost-minimized EC2 instance with Docker Compose for student demo) running `api`, `worker`, and `frontend` (Nginx).
- **Database**: Amazon RDS for PostgreSQL 16 (with `pgvector` extension enabled).
- **Cache/Broker**: Amazon ElastiCache for Redis (or container Redis on EC2 for low-cost demo).
- **Storage**: Private Amazon S3 bucket (SSE-S3 encrypted, block public access, presigned GET URLs for PDF preview).
- **LLM**: Dedicated GPU instance / Bedrock / external OpenAI-compatible API via `LLMClient` abstraction (Ollama local remains default for free dev).
- **CI/CD & Observability**: GitHub Actions (lint → test → build → push ECR → deploy via OIDC), CloudWatch Logs & alarms.
