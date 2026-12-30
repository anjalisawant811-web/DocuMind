# DocuMind AI — 50 Technical Interview Questions & Answers

> Tailored directly to DocuMind AI's actual architecture, code decisions, and real debugging lessons.

---

## Architecture & System Design (1–10)

1. **Walk me through DocuMind AI's end-to-end architecture.**
   React/TS/Tailwind SPA → FastAPI API → PostgreSQL 16 (`pgvector` + `tsvector` GIN) + Redis 7 + Celery worker (`PyMuPDF` + `BAAI/bge-small-en-v1.5` CPU) + Ollama (`qwen2.5:7b`). Ingestion is async (`pending → extracting → chunking → embedding → ready`); queries use RRF hybrid search and verified page-level RAG citations.
2. **Why use Redis + Celery instead of FastAPI `BackgroundTasks`?**
   `BackgroundTasks` runs inside API memory: crashes drop jobs and CPU-heavy parsing/embedding degrades HTTP latency. Celery + Redis provides durable queuing, retries with backoff, timeouts, and independent worker scaling.
3. **What is the Producer–Consumer pattern in this project?**
   FastAPI (producer) validates the PDF, writes it atomically to storage, inserts a `pending` row, enqueues a task ID to Redis, and returns immediately. Celery (consumer) executes extraction, chunking, and embedding asynchronously.
4. **Why separate `api` and `worker` containers even though they share one Docker image?**
   Identical code, different workloads: `api` scales for concurrent HTTP requests while `worker` scales for CPU-bound PDF/embedding bursts without starving API response times.
5. **Why keep `StorageBackend` and `LLMClient` behind Python `Protocol` interfaces?**
   Allows swapping local filesystem → AWS S3 and local Ollama → cloud OpenAI-compatible/Bedrock endpoints without rewriting route handlers or tests, and enables fast fake injection in Pytest.
6. **How did you design DocuMind for a 6 GB VRAM laptop GPU?**
   Run `qwen2.5:7b` (`num_ctx=2048`, ~4.1 GB VRAM) in Ollama on the RTX 4050 and run compact 384-dim `BAAI/bge-small-en-v1.5` (~130 MB) on CPU (`torch+cpu`), preventing CUDA OOM contention.
7. **Why use an application factory (`create_app(settings)`) instead of a module-level global `FastAPI()`?**
   Tests can inject isolated `Settings` (`app_env="testing"`, temp storage, unbound Redis port) without mutating global state.
8. **Difference between `/health/live` and `/health`?**
   `/health/live` checks only whether the HTTP process responds (container restart trigger). `/health` probes PostgreSQL (`pgvector`), Redis (`PING`), and Ollama (`/api/tags`) to report true readiness (`ok` vs `degraded`).
9. **How do correlation IDs (`X-Request-ID`) help in debugging?**
   `RequestContextMiddleware` validates/generates a UUID, stores it in a `contextvars.ContextVar`, returns it in the header, and attaches it to every JSON log line (`httpx`, access logs, error responses) so one user error traces cleanly across services.
10. **Why `contextvars.ContextVar` instead of `threading.local()` in FastAPI?**
    Async endpoints share an event-loop thread concurrently; `threading.local()` mixes state between coroutines, whereas `ContextVar` isolates state per async task context.

---

## Database, SQLAlchemy & `pgvector` (11–20)

11. **Why PostgreSQL + `pgvector` instead of adding a separate vector DB like Pinecone or Chroma?**
    Single source of truth! Atomic ACID transactions across documents, chunks, vectors, users, and citations; strict SQL `JOIN` / `WHERE user_id = :uid` tenant isolation; zero dual-write sync bugs; free/open-source locally and managed via RDS in AWS.
12. **Compare `HNSW` vs. `IVFFlat` indexes in `pgvector`.**
    `IVFFlat` clusters vectors into inverted lists (faster build, lower memory, needs training data, lower recall if poorly tuned). `HNSW` builds a navigable multi-layer graph with no training step, delivering higher recall and lower query latency at higher RAM cost.
13. **What are `m=16` and `ef_construction=64` on our HNSW index?**
    `m` controls max bi-directional links per node (graph connectivity/RAM); `ef_construction` controls search width during index build (build time vs recall quality).
14. **Why use `GENERATED ALWAYS AS (to_tsvector('english', content)) STORED` for `search_tsv`?**
    PostgreSQL keeps `search_tsv` permanently synchronized with `content` inside the same transaction, eliminating application sync bugs and duplicate network payloads.
15. **What does `passive_deletes=True` do on SQLAlchemy relationships?**
    Delegates cascading deletion directly to PostgreSQL's `ON DELETE CASCADE` foreign keys instead of lazy-loading thousands of child `document_chunks` into Python memory before deleting. (Caught during Phase 4 testing!)
16. **Why use UUID primary keys instead of auto-increment integers?**
    Prevents enumeration attacks (`/documents/1`, `/documents/2`), allows generating IDs client/service-side before DB insert (useful for `<user_id>/<doc_id>.pdf` storage keys), and simplifies future sharding/merging.
17. **Why enforce `UNIQUE (user_id, content_hash)` instead of `UNIQUE (content_hash)` globally?**
    Global uniqueness leaks whether another user uploaded the same confidential document (side-channel disclosure) and breaks multi-tenant isolation.
18. **Why `pool_pre_ping=True` on SQLAlchemy's engine?**
    Detects stale/closed TCP connections (after DB restarts or NAT timeouts) before handing them to a request handler.
19. **Why escape `\`, `%`, and `_` in `ILIKE` filename searches?**
    Unescaped `%` and `_` act as SQL wildcards causing unexpected matches and poor index behavior. Passing `escape="\\"` forces literal substring matching.
20. **How did you run Alembic migrations reproducibly in Docker/CI?**
    `alembic/env.py` reads `DATABASE_URL` dynamically from `Settings`, `0001_initial_schema` creates `vector` extension + all 10 tables + HNSW/GIN indexes, and CI validates `alembic upgrade head --sql`.

---

## Hybrid Search & RAG AI (21–30)

21. **Why hybrid search (`pgvector` + `tsvector`) beats vector-only or keyword-only search?**
    Dense embeddings match paraphrases ("early exit penalty" ≈ "termination fee"); sparse FTS nails exact tokens (`CVE-2024-3094`, clause numbers, acronyms). Together they maximize recall across diverse queries.
22. **Explain Reciprocal Rank Fusion (RRF) formula and intuition.**
    $$\text{RRF}(d) = \sum_{r \in \{\text{dense}, \text{sparse}\}} \frac{w_r}{k + \text{rank}_r(d)}$$
    It fuses ordinal *ranks* rather than uncalibrated scores (`k=60`), rewarding documents that rank well in *both* retrievers (`2/62 > 1/61`).
23. **Why use `normalize_embeddings=True` with cosine distance?**
    Unit vectors ($\|v\|_2=1$) make cosine similarity equal dot product and stabilize HNSW distance geometry (`similarity = 1 - cosine_distance`).
24. **Why prefix queries (not document chunks) for `BAAI/bge-small-en-v1.5`?**
    BGE models are trained for asymmetric retrieval where adding `"Represent this sentence for searching relevant passages: "` to short queries aligns them better with longer document passages.
25. **Why `websearch_to_tsquery` over `to_tsquery`?**
    `to_tsquery` throws syntax errors on raw user input with punctuation/spaces; `websearch_to_tsquery` safely parses natural queries, quotes, and `-exclusions`.
26. **Why chunk *within* each page rather than across page boundaries?**
    Guarantees every chunk maps unambiguously to a single 1-indexed `page_number`, enabling exact clickable page-level citations in the UI.
27. **How does chunk overlap help RAG accuracy?**
    Word-aligned trailing overlap (`200` chars) prevents splitting a key sentence/fact across two chunks and preserves boundary context for retrieval.
28. **How do you prevent hallucinated citations?**
    Assign deterministic `[C1]`, `[C2]` labels before calling Ollama, match every returned `[Cn]` against the server's `chunk_map`, strip unknown markers (e.g., `[C99]`), and persist only verified foreign-keyed `message_citations`.
29. **What is the evidence gate and why run it before invoking the LLM?**
    If retrieval finds zero keyword matches AND best dense similarity `< 0.30`, return an honest refusal immediately — saving GPU inference time and eliminating hallucinations on out-of-scope questions.
30. **Why cache document summaries under `UNIQUE (document_id, summary_type)`?**
    Turns multi-second GPU generations into sub-10ms DB reads on repeat opens while keeping `force_refresh=true` available on demand.

---

## Security & Authentication (31–40)

31. **Why Argon2id over SHA-256 or bcrypt for passwords?**
    Argon2id is memory-hard and CPU-hard, making GPU/ASIC cracking dramatically more expensive; random per-password salts prevent rainbow tables.
32. **Why store refresh tokens hashed with SHA-256 (not plaintext, not Argon2id)?**
    High-entropy random tokens (384 bits) cannot be dictionary-guessed like human passwords, so SHA-256 prevents session hijacking on DB leak while keeping indexed lookups sub-millisecond.
33. **Explain refresh token rotation and reuse detection.**
    Every `/refresh` revokes the presented token and issues a new one. Replaying an already-revoked token signals theft → server immediately revokes *all* active refresh tokens for that user.
34. **Why store the JWT access token in memory and refresh token in an `HttpOnly` cookie?**
    `localStorage` is fully readable by JS (XSS steals tokens). Keeping the access token in memory limits exposure, and `HttpOnly; SameSite=Lax; path=/api/v1/auth` protects the long-lived refresh credential from JS access and narrows CSRF surface.
35. **How do you prevent user enumeration on `/login`?**
    Identical generic error message (`"Invalid email or password."`) for unknown email vs. wrong password, plus dummy Argon2id hash verification when the email isn't found to equalize response timing.
36. **How do you prevent IDOR across every endpoint?**
    Derive `user_id` strictly from verified JWT, apply `WHERE user_id = :uid` in every query (including every `document_id` passed to search/conversations), and return `404` instead of `403` to avoid confirming foreign UUID existence.
37. **How do you defend against malicious PDF uploads?**
    Sanitize filename, allowlist `.pdf` + MIME, bound-read `max_bytes + 1` (prevent RAM DoS), reject 0-byte files, inspect `%PDF-` magic bytes, store under UUID keys, check `resolve().is_relative_to(base_dir)`, and serve previews with `Content-Security-Policy: sandbox` and `nosniff`.
38. **Explain indirect (document-based) prompt injection and your mitigations.**
    Hidden text inside a PDF tries to override system instructions. Mitigations: strip delimiter-breakout tags (`</retrieved_context>`, `<system>`, `<document_data>`), frame context as untrusted data, grant the RAG LLM zero tool/SQL permissions, enforce tenant isolation in SQL, and verify citations programmatically.
39. **Why separate rate limits by IP (auth) vs. by `user_id` (AI endpoints)?**
    Auth routes are unauthenticated (need IP limits against credential stuffing); AI routes share expensive GPU/CPU compute where per-user limits stop one noisy user from blocking coworkers sharing a corporate IP.
40. **Why set `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` on JSON APIs?**
    Blocks script execution and iframe embedding if a browser ever directly navigates to an API response; PDF preview explicitly overrides CSP to `sandbox`.

---

## Frontend, DevOps, Testing & Production Lessons (41–50)

41. **Why is single-flight refresh mandatory with rotating refresh tokens in React?**
    Parallel `401` responses would otherwise each call `/auth/refresh`; the second call sends an already-rotated token and triggers theft detection, logging the user out! Deduplicating into one shared promise fixes the race.
42. **Why load private PDFs via `fetch` + `URL.createObjectURL` instead of `<iframe src="...?token=...">`?**
    Prevents JWT leakage into server logs, browser history, and `Referer` headers; revoking the Blob URL prevents memory leaks.
43. **Why avoid `dangerouslySetInnerHTML` for rendering AI answers?**
    PDF text reflected by the LLM could carry `<script>` / `onerror=` XSS payloads. Plain React text nodes automatically HTML-escape output.
44. **Why disable `pickle` in Celery (`accept_content=["json"]`)?**
    Deserializing untrusted pickle payloads gives Remote Code Execution if Redis is compromised. JSON removes that entire vulnerability class.
45. **What do `task_acks_late=True` and `worker_prefetch_multiplier=1` do?**
    Late ack avoids dropping jobs if a worker crashes mid-PDF; prefetch `1` prevents one large PDF from starving idle workers.
46. **Why catch `starlette.exceptions.HTTPException` instead of `fastapi.HTTPException`?**
    Router-level `404`/`405` errors raise Starlette's parent class; handling only FastAPI's subclass skips your unified error envelope. (Real bug caught by Pytest!)
47. **How did you fix the Celery 5.7 + `redis-py` compatibility bug you hit in Phase 5?**
    Live worker startup raised `kombu.exceptions.VersionMismatch: requires redis-py >= 6.1.0`. Upgraded/pinned `redis==6.4.0` and widened enqueue catching to `KombuError`.
48. **What real latency improvement came from pooling the Redis client in Phase 9?**
    Reusing a cached `redis.Redis` connection pool dropped warm `/api/v1/health` latency from ~2,000 ms (cold socket/NAT handshake) down to **`p50 = 73.49 ms` / `p95 = 90.48 ms`**, with `auth_me` at **`10.32 ms`**, keyword search at **`17.30 ms`**, and hybrid search at **`54.29 ms`**.
49. **Why use multi-stage Dockerfiles running as non-root `appuser`?**
    Multi-stage builds keep compilers (`build-essential`, `node_modules`) out of final images (smaller attack surface & faster pulls); non-root execution limits blast radius on container compromise.
50. **How would you scale DocuMind to 10,000 concurrent users on AWS?**
    Move frontend to S3 + CloudFront, run stateless FastAPI & Celery on ECS Fargate with autoscaling (API on CPU/RPS, worker on Redis queue depth), upgrade to RDS PostgreSQL Multi-AZ (`pgvector` HNSW tuned) + ElastiCache Redis + S3 SSE storage, add OpenTelemetry tracing + CloudWatch alarms, and replace single-host Ollama with GPU autoscaling / Amazon Bedrock via the existing `LLMClient` interface.
