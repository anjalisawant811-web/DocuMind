# DocuMind AI — ATS-Friendly Resume Bullets & Project Pitch

> Every metric below comes directly from **actually executed** commands recorded in `docs/TEST_REPORT.md` (zero invented numbers).

---

## Resume Entry (Concise Format)

**DocuMind AI — Grounded Multi-Document RAG Platform** | *React, TypeScript, Tailwind CSS, FastAPI, PostgreSQL (`pgvector`), Redis, Celery, PyMuPDF, Sentence Transformers, Ollama, Docker, GitHub Actions*

- Engineered a full-stack, multi-tenant document intelligence platform enabling secure PDF ingestion, hybrid semantic + keyword search, document summarization, and multi-document RAG Q&A with clickable page-level citations.
- Built an asynchronous ingestion pipeline using **Redis + Celery** (JSON-only serialization, `acks_late`, exponential backoff) with **PyMuPDF** page-level extraction, scanned/encrypted/corrupt PDF detection, and CPU-bound **384-dim `BAAI/bge-small-en-v1.5`** batch embeddings.
- Implemented hybrid retrieval fusing **`pgvector` HNSW cosine similarity** and **PostgreSQL generated `tsvector` GIN full-text search** via **Reciprocal Rank Fusion (`k=60`)**, achieving **`17.3 ms` p50 keyword**, **`49.1 ms` p50 semantic**, and **`54.3 ms` p50 hybrid search** latency locally.
- Hardened security with **Argon2id** hashing, short-lived in-memory JWTs with rotating **`HttpOnly` refresh cookies** & reuse-attack session revocation, magic-byte PDF validation, UUID atomic storage, strict `user_id` IDOR isolation, Redis per-user/IP rate limiting, and **prompt-injection delimiter sanitization + programmatic citation verification**.
- Delivered automated quality gates: **42 Pytest tests (`85%` coverage)**, **Ruff**, **TypeScript + Vitest**, **Playwright E2E spec**, multi-stage **Dockerfiles**, **GitHub Actions CI**, and an **AWS deployment blueprint**.

---

## 60-Second Interview Elevator Pitch

> "DocuMind AI is a production-style, local-first RAG platform I built to let users securely upload and interrogate private PDFs without sending data to external APIs. Uploads are validated with magic-byte checks and SHA-256 deduplication, then processed asynchronously by Celery and Redis — extracting page-attributed text with PyMuPDF, flagging scanned image-only PDFs cleanly, and storing 384-dim `bge-small` embeddings alongside PostgreSQL's generated `tsvector` column. For retrieval, I fuse dense `pgvector` HNSW search and sparse GIN full-text search with Reciprocal Rank Fusion, delivering ~54 ms p50 hybrid search. On top of that, I built a prompt-injection-resistant Ollama RAG pipeline with an evidence refusal gate and a post-generation verifier that strips fabricated citations before persisting real page-level foreign keys — paired with a responsive React/TypeScript UI where clicking any citation opens the sandboxed PDF directly to that page."

---

## Technical Keywords for ATS

`React` `TypeScript` `Tailwind CSS` `Vite` `Python` `FastAPI` `SQLAlchemy 2.0` `Alembic` `PostgreSQL` `pgvector` `HNSW` `GIN` `Full-Text Search` `Reciprocal Rank Fusion (RRF)` `Redis` `Celery` `PyMuPDF` `Sentence Transformers` `RAG` `Ollama` `Argon2id` `JWT` `Refresh Token Rotation` `OWASP` `Prompt Injection Defense` `Rate Limiting` `Pytest` `Vitest` `Playwright` `Docker` `Nginx` `GitHub Actions` `CI/CD` `AWS` `ECS` `RDS` `S3` `CloudWatch`
