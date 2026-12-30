import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Cpu,
  Database,
  FileText,
  Loader2,
  Server,
  UploadCloud,
} from "lucide-react";
import { ApiError } from "../api/client";
import { listDocuments, uploadDocuments } from "../api/documents";
import { fetchHealth } from "../api/health";
import { StatusBadge } from "../components/StatusBadge";
import type {
  DocumentResponse,
  DocumentUploadBatchResponse,
  HealthResponse,
} from "../types/api";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function DashboardPage({
  onNavigate,
  onDocumentsChanged,
}: {
  onNavigate: (view: "documents" | "search" | "chat") => void;
  onDocumentsChanged: () => void;
}) {
  const [docs, setDocs] = useState<DocumentResponse[]>([]);
  const [totalDocs, setTotalDocs] = useState(0);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState<DocumentUploadBatchResponse | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadOverview = useCallback(async () => {
    setLoadError(null);
    try {
      const [docResp, healthResp] = await Promise.all([
        listDocuments({ limit: 100 }),
        fetchHealth().catch(() => null),
      ]);
      setDocs(docResp.items);
      setTotalDocs(docResp.total);
      if (healthResp) setHealth(healthResp.data);
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : "Failed to load dashboard data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    setUploading(true);
    setUploadError(null);
    setUploadResult(null);
    try {
      const res = await uploadDocuments(Array.from(fileList));
      setUploadResult(res);
      if (res.accepted_count > 0) {
        onDocumentsChanged();
        await loadOverview();
      }
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    void handleFiles(e.dataTransfer.files);
  };

  const readyCount = docs.filter((d) => d.status === "ready").length;
  const processingCount = docs.filter((d) =>
    ["pending", "extracting", "chunking", "embedding", "chunked"].includes(d.status),
  ).length;
  const failedCount = docs.filter((d) => d.status === "failed").length;
  const totalPages = docs.reduce((sum, d) => sum + d.page_count, 0);

  const depIcon = (name: string) => {
    if (name === "ollama") return Cpu;
    if (name === "postgresql_pgvector") return Database;
    return Server;
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Dashboard</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Live overview of your document library, processing pipeline, and AI services.
          </p>
        </div>
        <button
          type="button"
          onClick={() => onNavigate("chat")}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-indigo-500"
        >
          Ask RAG Assistant
        </button>
      </div>

      {loadError && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{loadError}</span>
        </div>
      )}

      <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Total Documents
          </p>
          <p className="mt-2 font-mono text-3xl font-bold">{loading ? "—" : totalDocs}</p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {totalPages} indexed pages
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Ready for AI
          </p>
          <p className="mt-2 font-mono text-3xl font-bold text-emerald-600 dark:text-emerald-400">
            {loading ? "—" : readyCount}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">Embedded in pgvector</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            In Pipeline
          </p>
          <p className="mt-2 font-mono text-3xl font-bold text-indigo-600 dark:text-indigo-400">
            {loading ? "—" : processingCount}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">Queued or processing</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Failed
          </p>
          <p className="mt-2 font-mono text-3xl font-bold text-rose-600 dark:text-rose-400">
            {loading ? "—" : failedCount}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">Scanned/corrupt/error</p>
        </div>
      </section>

      <section
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`rounded-2xl border-2 border-dashed p-8 text-center transition ${
          dragging
            ? "border-indigo-500 bg-indigo-50/70 dark:border-indigo-400 dark:bg-indigo-500/10"
            : "border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900"
        }`}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,application/pdf"
          multiple
          className="hidden"
          onChange={(e) => void handleFiles(e.target.files)}
        />
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-500/15 dark:text-indigo-300">
          {uploading ? (
            <Loader2 className="h-6 w-6 animate-spin" aria-hidden="true" />
          ) : (
            <UploadCloud className="h-6 w-6" aria-hidden="true" />
          )}
        </div>
        <h2 className="mt-4 text-base font-semibold">Upload PDF documents</h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Drag and drop one or multiple PDFs here (magic-byte verified, SHA-256 deduplicated).
        </p>
        <button
          type="button"
          disabled={uploading}
          onClick={() => fileInputRef.current?.click()}
          className="mt-4 inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 shadow-xs transition hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
        >
          Choose PDF Files
        </button>

        {uploadError && (
          <p className="mt-4 text-sm font-medium text-rose-600 dark:text-rose-400">{uploadError}</p>
        )}

        {uploadResult && (
          <div className="mx-auto mt-5 max-w-2xl rounded-xl border border-slate-200 bg-slate-50 p-4 text-left text-sm dark:border-slate-800 dark:bg-slate-950">
            <div className="mb-2 flex flex-wrap gap-3 text-xs font-semibold">
              <span className="text-emerald-600 dark:text-emerald-400">
                Accepted: {uploadResult.accepted_count}
              </span>
              <span className="text-amber-600 dark:text-amber-400">
                Duplicates: {uploadResult.duplicate_count}
              </span>
              <span className="text-rose-600 dark:text-rose-400">
                Rejected: {uploadResult.rejected_count}
              </span>
            </div>
            <ul className="space-y-1.5 text-xs">
              {uploadResult.results.map((item, idx) => (
                <li key={`${item.filename}-${idx}`} className="flex items-start gap-2">
                  {item.outcome === "accepted" ? (
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
                  ) : (
                    <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
                  )}
                  <span className="font-medium">{item.filename}</span>
                  <span className="text-slate-500 dark:text-slate-400">
                    {item.outcome === "accepted"
                      ? "Queued for background processing"
                      : `${item.error_code ?? item.outcome}: ${item.error_message ?? ""}`}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold">Recent Documents</h2>
            <button
              type="button"
              onClick={() => onNavigate("documents")}
              className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              View all
            </button>
          </div>

          {docs.length === 0 ? (
            <p className="py-6 text-center text-sm text-slate-500 dark:text-slate-400">
              No documents uploaded yet. Drop a PDF above to start!
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">
              {docs.slice(0, 5).map((doc) => (
                <li key={doc.id} className="flex items-center justify-between gap-3 py-3">
                  <div className="flex min-w-0 items-center gap-3">
                    <FileText className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">{doc.original_filename}</p>
                      <p className="text-xs text-slate-500 dark:text-slate-400">
                        {formatBytes(doc.file_size_bytes)} · {doc.page_count} page(s)
                      </p>
                    </div>
                  </div>
                  <StatusBadge variant={doc.status} />
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-4 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-indigo-500" aria-hidden="true" />
              <h2 className="text-base font-semibold">Live Service Status</h2>
            </div>
            {health && <StatusBadge variant={health.status} />}
          </div>

          {!health ? (
            <p className="py-6 text-center text-sm text-slate-500 dark:text-slate-400">
              Unable to fetch live health report.
            </p>
          ) : (
            <div className="space-y-3">
              {health.dependencies.map((dep) => {
                const Icon = depIcon(dep.name);
                return (
                  <div
                    key={dep.name}
                    className="flex items-center justify-between gap-3 rounded-xl bg-slate-50 px-3.5 py-2.5 dark:bg-slate-800/60"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <Icon className="h-4 w-4 shrink-0 text-indigo-500" aria-hidden="true" />
                      <div className="min-w-0">
                        <p className="text-sm font-medium capitalize">
                          {dep.name.replace(/_/g, " ")}
                        </p>
                        <p className="truncate text-xs text-slate-500 dark:text-slate-400">
                          {dep.detail}
                        </p>
                      </div>
                    </div>
                    <StatusBadge variant={dep.status} />
                  </div>
                );
              })}
              <p className="pt-1 font-mono text-xs text-slate-500 dark:text-slate-400">
                LLM: {health.configured_llm_model} · Embed: {health.configured_embedding_model}
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
