import { useEffect, useState, type FormEvent } from "react";
import { AlertCircle, ExternalLink, FileText, Loader2, Search, SlidersHorizontal } from "lucide-react";
import { ApiError } from "../api/client";
import { listDocuments } from "../api/documents";
import { searchDocuments } from "../api/search";
import type { PreviewTarget } from "../components/PdfPreviewDrawer";
import type { DocumentResponse, SearchMode, SearchResponse } from "../types/api";

const MODES: Array<{ id: SearchMode; label: string; hint: string }> = [
  { id: "hybrid", label: "Hybrid (RRF)", hint: "Best overall: combines pgvector + PostgreSQL FTS" },
  { id: "semantic", label: "Semantic", hint: "Dense meaning/paraphrase similarity" },
  { id: "keyword", label: "Keyword", hint: "Exact lexical terms, codes & IDs" },
];

export function SearchPage({ onPreview }: { onPreview: (target: PreviewTarget) => void }) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const [readyDocs, setReadyDocs] = useState<DocumentResponse[]>([]);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<SearchResponse | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const res = await listDocuments({ status: "ready", limit: 100 });
        setReadyDocs(res.items);
      } catch {
        // Non-blocking: search itself will report any backend failure.
      }
    })();
  }, []);

  const toggleDoc = (docId: string) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
    );
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (query.trim().length < 2) return;
    setLoading(true);
    setError(null);
    try {
      const res = await searchDocuments({
        query: query.trim(),
        mode,
        document_ids: selectedDocIds.length > 0 ? selectedDocIds : undefined,
        top_k: 10,
      });
      setResponse(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Search failed. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Hybrid Search</h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Compare dense semantic vectors, exact full-text search, and Reciprocal Rank Fusion (RRF).
        </p>
      </div>

      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Search
              className="pointer-events-none absolute top-3 left-3.5 h-4 w-4 text-slate-400"
              aria-hidden="true"
            />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              minLength={2}
              required
              placeholder="Search concepts, clauses, CVE codes, or exact phrases…"
              className="w-full rounded-lg border border-slate-300 bg-white py-2.5 pr-3 pl-10 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950"
            />
          </div>
          <button
            type="submit"
            disabled={loading || query.trim().length < 2}
            className="inline-flex h-10 items-center justify-center gap-2 rounded-lg bg-indigo-600 px-5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-500 disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            Search
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => setMode(m.id)}
              title={m.hint}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                mode === m.id
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
              }`}
            >
              {m.label}
            </button>
          ))}
          <span className="text-xs text-slate-500 dark:text-slate-400">
            {MODES.find((m) => m.id === mode)?.hint}
          </span>
        </div>

        {readyDocs.length > 0 && (
          <div className="border-t border-slate-100 pt-3 dark:border-slate-800">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-slate-500 dark:text-slate-400">
              <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
              Scope to documents ({selectedDocIds.length === 0 ? "all ready" : selectedDocIds.length})
            </div>
            <div className="flex flex-wrap gap-1.5">
              {readyDocs.map((doc) => {
                const selected = selectedDocIds.includes(doc.id);
                return (
                  <button
                    key={doc.id}
                    type="button"
                    onClick={() => toggleDoc(doc.id)}
                    className={`inline-flex max-w-[220px] items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition ${
                      selected
                        ? "border-indigo-500 bg-indigo-50 text-indigo-700 dark:border-indigo-400 dark:bg-indigo-500/20 dark:text-indigo-200"
                        : "border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                    }`}
                  >
                    <FileText className="h-3 w-3 shrink-0" aria-hidden="true" />
                    <span className="truncate">{doc.original_filename}</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </form>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {response && (
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
            <span>
              <strong>{response.total_results}</strong> result(s) for “{response.query}” using{" "}
              <strong className="uppercase">{response.mode}</strong>
            </span>
            <span className="font-mono">
              {response.latency_ms.toFixed(1)} ms · RRF k={response.rrf_k}
            </span>
          </div>

          {response.results.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white py-12 text-center text-sm text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
              No matching passages found across your ready documents.
            </div>
          ) : (
            response.results.map((hit) => (
              <article
                key={hit.chunk_id}
                className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold">{hit.original_filename}</span>
                    <span className="rounded-md bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                      Page {hit.page_number}
                    </span>
                    {hit.match_sources.map((src) => (
                      <span
                        key={src}
                        className={`rounded-md px-2 py-0.5 text-[11px] font-medium uppercase ${
                          src === "dense"
                            ? "bg-violet-50 text-violet-700 dark:bg-violet-500/15 dark:text-violet-300"
                            : "bg-sky-50 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300"
                        }`}
                      >
                        {src}
                      </span>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      onPreview({
                        documentId: hit.document_id,
                        filename: hit.original_filename,
                        pageNumber: hit.page_number,
                        status: "ready",
                      })
                    }
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    Open Page {hit.page_number}
                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  </button>
                </div>

                <p className="mt-3 text-sm leading-relaxed text-slate-700 dark:text-slate-200">
                  {hit.snippet}
                </p>

                <div className="mt-3 flex flex-wrap gap-4 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                  <span>score={hit.score}</span>
                  {hit.dense_similarity !== null && (
                    <span>
                      dense_sim={hit.dense_similarity} (rank #{hit.dense_rank})
                    </span>
                  )}
                  {hit.sparse_score !== null && (
                    <span>
                      sparse={hit.sparse_score} (rank #{hit.sparse_rank})
                    </span>
                  )}
                </div>
              </article>
            ))
          )}
        </section>
      )}
    </div>
  );
}
