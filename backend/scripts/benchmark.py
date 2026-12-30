"""Live benchmark measuring genuine cold/warm latencies against the running DocuMind stack.

Usage (requires Docker Postgres/Redis, FastAPI on :8000, Celery worker, and Ollama on :11434):
    python scripts/benchmark.py
"""

from __future__ import annotations

import statistics
import time

import httpx
import pymupdf

BASE_URL = "http://127.0.0.1:8000"
BENCH_EMAIL = "bench.verify@example.com"
BENCH_PASS = "BenchPassword123"


def _make_pdf() -> bytes:
    doc = pymupdf.open()
    pages = [
        (
            "Security Advisory: Vulnerability CVE-2024-3094 impacts Linux build servers running "
            "affected compression libraries. Patch all affected hosts within 48 hours."
        ),
        (
            "Commercial Agreement: Early termination incurs a fee equal to 25 percent of the "
            "remaining annual contract value. Invoices are due net 30 days from receipt."
        ),
        (
            "Operations Guide: Daily encrypted PostgreSQL backups are retained for 30 days with "
            "automated quarterly restore verification drills."
        ),
    ]
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 750), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def _percentile(samples: list[float], pct: float) -> float:
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, round((pct / 100) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def _measure(label: str, fn, iterations: int = 5) -> dict[str, float]:
    times: list[float] = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        times.append((time.perf_counter() - start) * 1000)
    stats = {
        "n": iterations,
        "min_ms": round(min(times), 2),
        "p50_ms": round(statistics.median(times), 2),
        "p95_ms": _percentile(times, 95),
        "max_ms": round(max(times), 2),
    }
    print(
        f"{label:32s} n={stats['n']}  min={stats['min_ms']:7.2f}ms  "
        f"p50={stats['p50_ms']:7.2f}ms  p95={stats['p95_ms']:7.2f}ms  "
        f"max={stats['max_ms']:7.2f}ms"
    )
    return stats


def main() -> None:
    with httpx.Client(base_url=BASE_URL, timeout=180.0) as client:
        # 1. Health cold vs warm (shows Redis pool caching effect)
        t0 = time.perf_counter()
        r = client.get("/api/v1/health")
        r.raise_for_status()
        print(f"health_cold                      {(time.perf_counter()-t0)*1000:7.2f}ms  "
              f"status={r.json()['status']}")
        _measure("health_warm", lambda: client.get("/api/v1/health").raise_for_status(), 5)

        # 2. Register or login benchmark user
        reg = client.post(
            "/api/v1/auth/register",
            json={"email": BENCH_EMAIL, "full_name": "Benchmark Runner", "password": BENCH_PASS},
        )
        if reg.status_code == 201:
            token = reg.json()["access_token"]
        else:
            login = client.post(
                "/api/v1/auth/login",
                json={"email": BENCH_EMAIL, "password": BENCH_PASS},
            )
            login.raise_for_status()
            token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        _measure(
            "auth_me",
            lambda: client.get("/api/v1/auth/me", headers=headers).raise_for_status(),
            5,
        )

        # 3. Upload + full Celery extraction/chunking/embedding time
        t_up = time.perf_counter()
        up = client.post(
            "/api/v1/documents",
            headers=headers,
            files=[("files", ("bench_3page.pdf", _make_pdf(), "application/pdf"))],
        )
        up.raise_for_status()
        doc_id = up.json()["results"][0]["document"]["id"]
        upload_ms = (time.perf_counter() - t_up) * 1000

        deadline = time.time() + 180.0
        while time.time() < deadline:
            st = client.get(f"/api/v1/documents/{doc_id}/status", headers=headers).json()
            if st["status"] in ("ready", "failed"):
                break
            time.sleep(0.25)
        ingest_ms = (time.perf_counter() - t_up) * 1000
        assert st["status"] == "ready", f"Ingestion failed: {st}"
        print(f"upload_enqueue                   {upload_ms:7.2f}ms")
        print(f"upload_to_ready_3page_pdf        {ingest_ms:7.2f}ms  chunks={st['chunk_count']}")

        # 4. Warm hybrid, semantic, and keyword search latencies
        # First call warms SentenceTransformer singleton in API process.
        t_sc = time.perf_counter()
        client.post(
            "/api/v1/search",
            headers=headers,
            json={"query": "CVE-2024-3094", "mode": "hybrid"},
        ).raise_for_status()
        print(f"search_hybrid_cold_model_load    {(time.perf_counter()-t_sc)*1000:7.2f}ms")

        for mode, query in (
            ("keyword", "CVE-2024-3094"),
            ("semantic", "penalty for ending agreement early"),
            ("hybrid", "backup retention and restore verification"),
        ):
            _measure(
                f"search_{mode}_warm",
                lambda m=mode, q=query: client.post(
                    "/api/v1/search", headers=headers, json={"query": q, "mode": m}
                ).raise_for_status(),
                5,
            )

        # 5. Summary uncached vs cached
        t_s1 = time.perf_counter()
        s1 = client.post(
            f"/api/v1/documents/{doc_id}/summarize",
            headers=headers,
            json={"summary_type": "short"},
        )
        s1.raise_for_status()
        print(f"summary_short_uncached_llm       {(time.perf_counter()-t_s1)*1000:7.2f}ms  "
              f"model={s1.json()['model_name']}")
        _measure(
            "summary_short_cached_db",
            lambda: client.post(
                f"/api/v1/documents/{doc_id}/summarize",
                headers=headers,
                json={"summary_type": "short"},
            ).raise_for_status(),
            5,
        )

        # 6. RAG Q&A (real Ollama) + refusal (no LLM call)
        conv = client.post(
            "/api/v1/conversations",
            headers=headers,
            json={"document_ids": [doc_id], "title": "Benchmark Chat"},
        )
        conv.raise_for_status()
        conv_id = conv.json()["id"]

        t_rag = time.perf_counter()
        rag = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers=headers,
            json={"question": "What is the patching deadline for CVE-2024-3094?"},
        )
        rag.raise_for_status()
        rd = rag.json()
        print(f"rag_qa_grounded_llm              {(time.perf_counter()-t_rag)*1000:7.2f}ms  "
              f"grounded={rd['grounded']} cits={len(rd['assistant_message']['citations'])}")

        t_ref = time.perf_counter()
        ref = client.post(
            f"/api/v1/conversations/{conv_id}/messages",
            headers=headers,
            json={"question": "Who won the 2022 FIFA World Cup?"},
        )
        ref.raise_for_status()
        print(f"rag_refusal_no_llm               {(time.perf_counter()-t_ref)*1000:7.2f}ms  "
              f"refused={ref.json()['refused']}")

        # Cleanup via API
        client.delete(f"/api/v1/conversations/{conv_id}", headers=headers)
        client.delete(f"/api/v1/documents/{doc_id}", headers=headers)


if __name__ == "__main__":
    main()
