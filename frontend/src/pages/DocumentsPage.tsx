import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Eye,
  FileText,
  Loader2,
  MessageSquarePlus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { ApiError } from "../api/client";
import {
  deleteDocument,
  listDocuments,
  reprocessDocument,
  uploadDocuments,
} from "../api/documents";
import type { PreviewTarget } from "../components/PdfPreviewDrawer";
import { StatusBadge } from "../components/StatusBadge";
import type { DocumentResponse, DocumentUploadBatchResponse } from "../types/api";

const STATUS_FILTERS = ["", "ready", "pending", "extracting", "embedding", "failed"];
const IN_FLIGHT_STATUSES = new Set(["pending", "extracting", "chunking", "embedding"]);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function DocumentsPage({
  onPreview,
  onStartChatWithDoc,
  refreshToken,
}: {
  onPreview: (target: PreviewTarget) => void;
  onStartChatWithDoc: (doc: DocumentResponse) => void;
  refreshToken: number;
}) {
  const [docs, setDocs] = useState<DocumentResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [batchResult, setBatchResult] = useState<DocumentUploadBatchResponse | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const loadDocs = useCallback(async () => {
    setError(null);
    try {
      const res = await listDocuments({ search, status: statusFilter, limit: 50 });
      setDocs(res.items);
      setTotal(res.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load documents.");
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs, refreshToken]);

  // Auto-poll every 2.5s while any document is still processing in Celery.
  useEffect(() => {
    const hasInFlight = docs.some((d) => IN_FLIGHT_STATUSES.has(d.status));
    if (!hasInFlight) return;
    const id = window.setInterval(() => {
      void loadDocs();
    }, 2500);
    return () => window.clearInterval(id);
  }, [docs, loadDocs]);

  const handleUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setBatchResult(null);
    setError(null);
    try {
      const res = await uploadDocuments(Array.from(files));
      setBatchResult(res);
      await loadDocs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const handleDelete = async (doc: DocumentResponse) => {
    if (!window.confirm(`Permanently delete "${doc.original_filename}" and all its embeddings?`)) {
      return;
    }
    setBusyId(doc.id);
    try {
      await deleteDocument(doc.id);
      await loadDocs();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete document.");
    } finally {
      setBusyId(null);
    }
  };

  const handleReprocess = async (doc: DocumentResponse) => {
    setBusyId(doc.id);
    try {
      await reprocessDocument(doc.id);
      await loadDocs();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reprocess document.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Documents</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            {total} private document{total === 1 ? "" : "s"} in your library.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,application/pdf"
            multiple
            className="hidden"
            onChange={(e) => void handleUpload(e.target.files)}
          />
          <button
            type="button"
            onClick={() => void loadDocs()}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            Refresh
          </button>
          <button
            type="button"
            disabled={uploading}
            onClick={() => fileRef.current?.click()}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-indigo-600 px-3.5 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-500 disabled:opacity-50"
          >
            {uploading ? (
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            ) : (
              <Upload className="h-4 w-4" aria-hidden="true" />
            )}
            Upload PDFs
          </button>
        </div>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative max-w-sm flex-1">
          <Search
            className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search filenames…"
            className="w-full rounded-lg border border-slate-300 bg-white py-2 pr-3 pl-9 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-900"
          />
        </div>

        <div className="flex flex-wrap gap-1.5">
          {STATUS_FILTERS.map((st) => (
            <button
              key={st || "all"}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`rounded-full px-3 py-1 text-xs font-medium capitalize transition ${
                statusFilter === st
                  ? "bg-indigo-600 text-white"
                  : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
              }`}
            >
              {st || "All"}
            </button>
          ))}
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {batchResult && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 text-xs dark:border-slate-800 dark:bg-slate-900">
          <p className="font-semibold">
            Upload complete: {batchResult.accepted_count} accepted · {batchResult.duplicate_count}{" "}
            duplicate · {batchResult.rejected_count} rejected
          </p>
          {batchResult.results
            .filter((r) => r.outcome !== "accepted")
            .map((r, i) => (
              <p key={i} className="mt-1 text-rose-600 dark:text-rose-400">
                {r.filename}: {r.error_message} ({r.error_code})
              </p>
            ))}
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center gap-2 rounded-2xl border border-slate-200 bg-white py-16 text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
          <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
          Loading documents…
        </div>
      ) : docs.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white py-16 text-center dark:border-slate-700 dark:bg-slate-900">
          <FileText className="mx-auto h-10 w-10 text-slate-400" aria-hidden="true" />
          <p className="mt-3 text-sm font-medium">No documents found</p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Upload a PDF or clear your active search/filter.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {docs.map((doc) => {
            const pct = doc.latest_job?.progress_percent ?? 0;
            const inFlight = IN_FLIGHT_STATUSES.has(doc.status);
            return (
              <article
                key={doc.id}
                className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs transition dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="flex min-w-0 flex-1 items-start gap-3">
                    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 dark:bg-indigo-500/15 dark:text-indigo-300">
                      <FileText className="h-5 w-5" aria-hidden="true" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="truncate text-sm font-semibold">{doc.original_filename}</h3>
                        <StatusBadge variant={doc.status} />
                      </div>
                      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                        {formatBytes(doc.file_size_bytes)} · {doc.page_count} page(s) · Step:{" "}
                        <span className="font-mono">
                          {doc.latest_job?.current_step ?? doc.status}
                        </span>
                      </p>

                      {inFlight && (
                        <div className="mt-2.5 max-w-xs">
                          <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                            <div
                              className="h-full rounded-full bg-indigo-600 transition-all duration-300"
                              style={{ width: `${Math.max(5, pct)}%` }}
                            />
                          </div>
                          <p className="mt-1 text-[11px] text-slate-500">{pct}% complete</p>
                        </div>
                      )}

                      {doc.error_message && (
                        <p className="mt-2 rounded-lg bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">
                          <strong>{doc.error_code ?? "ERROR"}:</strong> {doc.error_message}
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        onPreview({
                          documentId: doc.id,
                          filename: doc.original_filename,
                          initialTab: "preview",
                          status: doc.status,
                        })
                      }
                      className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
                    >
                      <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                      Preview
                    </button>
                    {doc.status === "ready" && (
                      <>
                        <button
                          type="button"
                          onClick={() =>
                            onPreview({
                              documentId: doc.id,
                              filename: doc.original_filename,
                              initialTab: "summary",
                              status: doc.status,
                            })
                          }
                          className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 px-2.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
                        >
                          <Sparkles className="h-3.5 w-3.5 text-indigo-500" aria-hidden="true" />
                          Summary
                        </button>
                        <button
                          type="button"
                          onClick={() => onStartChatWithDoc(doc)}
                          className="inline-flex h-8 items-center gap-1 rounded-lg bg-indigo-600 px-2.5 text-xs font-medium text-white hover:bg-indigo-500"
                        >
                          <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
                          Ask AI
                        </button>
                      </>
                    )}
                    {(doc.status === "failed" || doc.error_code === "BROKER_UNAVAILABLE") && (
                      <button
                        type="button"
                        disabled={busyId === doc.id}
                        onClick={() => void handleReprocess(doc)}
                        className="inline-flex h-8 items-center gap-1 rounded-lg border border-amber-300 bg-amber-50 px-2.5 text-xs font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50 dark:border-amber-500/40 dark:bg-amber-500/10 dark:text-amber-300"
                      >
                        <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                        Retry
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busyId === doc.id}
                      onClick={() => void handleDelete(doc)}
                      aria-label={`Delete ${doc.original_filename}`}
                      className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 text-slate-500 hover:border-rose-300 hover:bg-rose-50 hover:text-rose-600 disabled:opacity-50 dark:border-slate-700 dark:hover:border-rose-500/40 dark:hover:bg-rose-500/10 dark:hover:text-rose-300"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
