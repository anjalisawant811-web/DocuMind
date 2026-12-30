import { AlertTriangle, CheckCircle2, Clock, Loader2 } from "lucide-react";

type BadgeVariant =
  | "ok"
  | "degraded"
  | "unavailable"
  | "not_configured"
  | "pending"
  | "extracting"
  | "chunking"
  | "embedding"
  | "chunked"
  | "ready"
  | "failed"
  | string;

const STYLES: Record<string, { classes: string; label: string; icon: "ok" | "warn" | "spin" | "clock" }> = {
  ok: {
    classes:
      "bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
    label: "Healthy",
    icon: "ok",
  },
  ready: {
    classes:
      "bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
    label: "Ready",
    icon: "ok",
  },
  degraded: {
    classes:
      "bg-amber-50 text-amber-700 ring-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
    label: "Degraded",
    icon: "warn",
  },
  unavailable: {
    classes:
      "bg-rose-50 text-rose-700 ring-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-500/30",
    label: "Unavailable",
    icon: "warn",
  },
  failed: {
    classes:
      "bg-rose-50 text-rose-700 ring-rose-200 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-500/30",
    label: "Failed",
    icon: "warn",
  },
  pending: {
    classes:
      "bg-slate-100 text-slate-600 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700",
    label: "Queued",
    icon: "clock",
  },
  extracting: {
    classes:
      "bg-sky-50 text-sky-700 ring-sky-200 dark:bg-sky-500/15 dark:text-sky-300 dark:ring-sky-500/30",
    label: "Extracting",
    icon: "spin",
  },
  chunking: {
    classes:
      "bg-indigo-50 text-indigo-700 ring-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30",
    label: "Chunking",
    icon: "spin",
  },
  embedding: {
    classes:
      "bg-violet-50 text-violet-700 ring-violet-200 dark:bg-violet-500/15 dark:text-violet-300 dark:ring-violet-500/30",
    label: "Embedding",
    icon: "spin",
  },
  chunked: {
    classes:
      "bg-amber-50 text-amber-700 ring-amber-200 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
    label: "Chunked",
    icon: "clock",
  },
  not_configured: {
    classes:
      "bg-slate-100 text-slate-600 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700",
    label: "Planned",
    icon: "clock",
  },
};

export function StatusBadge({ variant, label }: { variant: BadgeVariant; label?: string }) {
  const cfg = STYLES[variant] ?? {
    classes:
      "bg-slate-100 text-slate-600 ring-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-700",
    label: variant,
    icon: "clock" as const,
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${cfg.classes}`}
    >
      {cfg.icon === "ok" && <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />}
      {cfg.icon === "warn" && <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />}
      {cfg.icon === "spin" && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
      {cfg.icon === "clock" && <Clock className="h-3.5 w-3.5" aria-hidden="true" />}
      {label ?? cfg.label}
    </span>
  );
}
