import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Download,
  FileText,
  Loader2,
  RefreshCw,
  Sparkles,
  X,
} from "lucide-react";
import { ApiError } from "../api/client";
import {
  fetchDocumentBlob,
  listDocumentSummaries,
  summarizeDocument,
} from "../api/documents";
import type { SummaryResponse, SummaryType } from "../types/api";

export interface PreviewTarget {
  documentId: string;
  filename: string;
  pageNumber?: number;
  initialTab?: "preview" | "summary";
  status?: string;
}

const SUMMARY_TABS: Array<{ id: SummaryType; label: string }> = [
  { id: "short", label: "Short" },
  { id: "detailed", label: "Detailed" },
  { id: "key_points", label: "Key Points" },
];

export function PdfPreviewDrawer({
  target,
  onClose,
}: {
  target: PreviewTarget | null;
  onClose: () => void;
}) {
  const [tab, setTab] = useState<"preview" | "summary">("preview");
  const [blobUrl, setBlobUrl] = useState<string | null>(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState<string | null>(null);

  const [summaryType, setSummaryType] = useState<SummaryType>("short");
  const [summaries, setSummaries] = useState<Partial<Record<SummaryType, SummaryResponse>>>({});
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [summaryError, setSummaryError] = useState<string | null>(null);

  useEffect(() => {
    if (!target) return;
    setTab(target.initialTab ?? "preview");
    setSummaryType("short");
    setSummaries({});
    setSummaryError(null);
    setPdfError(null);

    let revoked = false;
    let localUrl: string | null = null;
    setPdfLoading(true);
    setBlobUrl(null);

    void (async () => {
      try {
        const blob = await fetchDocumentBlob(target.documentId);
        if (revoked) return;
        localUrl = URL.createObjectURL(blob);
        setBlobUrl(localUrl);
      } catch (err) {
        if (revoked) return;
        setPdfError(
          err instanceof ApiError ? err.message : "Unable to load PDF preview from backend.",
        );
      } finally {
        if (!revoked) setPdfLoading(false);
      }
    })();

    if (target.status === "ready" || !target.status) {
      void (async () => {
        try {
          const cachedList = await listDocumentSummaries(target.documentId);
          if (revoked) return;
          const map: Partial<Record<SummaryType, SummaryResponse>> = {};
          for (const item of cachedList) {
            map[item.summary_type] = item;
          }
          setSummaries(map);
        } catch {
          // Non-fatal: user can generate summary manually.
        }
      })();
    }

    return () => {
      revoked = true;
      if (localUrl) URL.revokeObjectURL(localUrl);
    };
  }, [target]);

  if (!target) return null;

  const activeSummary = summaries[summaryType];
  const iframeSrc = blobUrl
    ? `${blobUrl}#page=${target.pageNumber && target.pageNumber > 0 ? target.pageNumber : 1}`
    : null;

  const handleGenerateSummary = async (forceRefresh = false) => {
    setSummaryLoading(true);
    setSummaryError(null);
    try {
      const result = await summarizeDocument(target.documentId, summaryType, forceRefresh);
      setSummaries((prev) => ({ ...prev, [summaryType]: result }));
    } catch (err) {
      setSummaryError(
        err instanceof ApiError
          ? err.message
          : "Unable to generate summary. Confirm Ollama is running.",
      );
    } finally {
      setSummaryLoading(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-label={`Preview ${target.filename}`}
    >
      <div className="flex h-full w-full max-w-3xl flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        <header className="flex items-center justify-between gap-3 border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600 dark:bg-indigo-500/15 dark:text-indigo-300">
              <FileText className="h-5 w-5" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <h2 className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
                {target.filename}
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {target.pageNumber ? `Opened at page ${target.pageNumber}` : "Sandboxed PDF viewer"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {blobUrl && (
              <a
                href={blobUrl}
                download={target.filename}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                Download
              </a>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close preview drawer"
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:hover:bg-slate-800 dark:hover:text-slate-100"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </header>

        <div className="flex border-b border-slate-200 px-5 dark:border-slate-800">
          <button
            type="button"
            onClick={() => setTab("preview")}
            className={`border-b-2 px-3 py-2.5 text-sm font-medium transition ${
              tab === "preview"
                ? "border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400"
                : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            PDF Preview
          </button>
          <button
            type="button"
            onClick={() => setTab("summary")}
            className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-sm font-medium transition ${
              tab === "summary"
                ? "border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400"
                : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            AI Summary
          </button>
        </div>

        <div className="flex-1 overflow-auto p-4">
          {tab === "preview" ? (
            pdfLoading ? (
              <div className="flex h-full items-center justify-center gap-2 text-sm text-slate-500">
                <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
                Loading authenticated PDF stream…
              </div>
            ) : pdfError ? (
              <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{pdfError}</span>
              </div>
            ) : iframeSrc ? (
              <iframe
                key={iframeSrc}
                src={iframeSrc}
                title={target.filename}
                className="h-full min-h-[70vh] w-full rounded-xl border border-slate-200 bg-slate-100 dark:border-slate-700 dark:bg-slate-950"
              />
            ) : null
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-1 dark:border-slate-700 dark:bg-slate-800">
                  {SUMMARY_TABS.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        setSummaryType(item.id);
                        setSummaryError(null);
                      }}
                      className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                        summaryType === item.id
                          ? "bg-white text-slate-900 shadow-xs dark:bg-slate-900 dark:text-slate-100"
                          : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
                      }`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={() => void handleGenerateSummary(Boolean(activeSummary))}
                  disabled={summaryLoading || (target.status !== undefined && target.status !== "ready")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {summaryLoading ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : activeSummary ? (
                    <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {activeSummary ? "Regenerate" : "Generate Summary"}
                </button>
              </div>

              {target.status && target.status !== "ready" && (
                <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
                  Summarization becomes available once document status reaches <strong>ready</strong>.
                </p>
              )}

              {summaryError && (
                <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{summaryError}</span>
                </div>
              )}

              {activeSummary ? (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-5 dark:border-slate-800 dark:bg-slate-950">
                  <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                    <span className="rounded-md bg-slate-200/70 px-2 py-0.5 font-mono dark:bg-slate-800">
                      {activeSummary.model_name}
                    </span>
                    <span
                      className={`rounded-md px-2 py-0.5 font-medium ${
                        activeSummary.cached
                          ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-500/20 dark:text-emerald-300"
                          : "bg-indigo-100 text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-300"
                      }`}
                    >
                      {activeSummary.cached ? "Cached" : "Freshly Generated"}
                    </span>
                  </div>
                  <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800 dark:text-slate-200">
                    {activeSummary.summary_text}
                  </div>
                </div>
              ) : (
                !summaryLoading && (
                  <div className="rounded-xl border border-dashed border-slate-300 p-10 text-center text-sm text-slate-500 dark:border-slate-700 dark:text-slate-400">
                    No cached <strong>{summaryType.replace("_", " ")}</strong> summary yet. Click{" "}
                    <strong>Generate Summary</strong> to run local Ollama inference.
                  </div>
                )
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
