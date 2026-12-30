import { API_BASE_URL, apiGet, apiRequest, getAccessToken } from "./client";
import type {
  DocumentListResponse,
  DocumentResponse,
  DocumentStatusResponse,
  DocumentUploadBatchResponse,
  SummaryResponse,
  SummaryType,
} from "../types/api";

export async function listDocuments(params: {
  search?: string;
  status?: string;
  limit?: number;
  offset?: number;
} = {}): Promise<DocumentListResponse> {
  const qs = new URLSearchParams();
  if (params.search?.trim()) qs.set("search", params.search.trim());
  if (params.status?.trim()) qs.set("status", params.status.trim());
  if (params.limit !== undefined) qs.set("limit", String(params.limit));
  if (params.offset !== undefined) qs.set("offset", String(params.offset));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const res = await apiGet<DocumentListResponse>(`/api/v1/documents${suffix}`);
  return res.data;
}

export async function uploadDocuments(files: File[]): Promise<DocumentUploadBatchResponse> {
  const formData = new FormData();
  for (const file of files) {
    formData.append("files", file);
  }
  // Upload batches can return 201 (some accepted), 400 (all rejected), 409 (all dup), 413 (too big).
  // Parse the structured batch JSON even for 400/409/413 so users see per-file reasons!
  const token = getAccessToken();
  const response = await fetch(`${API_BASE_URL}/api/v1/documents`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    credentials: "include",
    body: formData,
  });
  const text = await response.text();
  if (response.status === 401) {
    // Delegate through apiRequest so silent refresh triggers cleanly.
    const retry = await apiRequest<DocumentUploadBatchResponse>("/api/v1/documents", {
      method: "POST",
      formData,
      timeoutMs: 60000,
    });
    return retry.data;
  }
  const parsed = JSON.parse(text) as DocumentUploadBatchResponse & { error?: { message?: string } };
  if (Array.isArray(parsed.results)) {
    return parsed;
  }
  throw new Error(parsed.error?.message ?? `Upload failed with status ${response.status}`);
}

export async function getDocument(documentId: string): Promise<DocumentResponse> {
  const res = await apiGet<DocumentResponse>(`/api/v1/documents/${documentId}`);
  return res.data;
}

export async function getDocumentStatus(documentId: string): Promise<DocumentStatusResponse> {
  const res = await apiGet<DocumentStatusResponse>(`/api/v1/documents/${documentId}/status`);
  return res.data;
}

export async function reprocessDocument(documentId: string): Promise<DocumentStatusResponse> {
  const res = await apiRequest<DocumentStatusResponse>(
    `/api/v1/documents/${documentId}/reprocess`,
    { method: "POST" },
  );
  return res.data;
}

export async function deleteDocument(documentId: string): Promise<void> {
  await apiRequest<void>(`/api/v1/documents/${documentId}`, {
    method: "DELETE",
    responseType: "void",
  });
}

export async function fetchDocumentBlob(documentId: string): Promise<Blob> {
  const res = await apiRequest<Blob>(`/api/v1/documents/${documentId}/content`, {
    method: "GET",
    responseType: "blob",
    timeoutMs: 30000,
  });
  return res.data;
}

export async function listDocumentSummaries(documentId: string): Promise<SummaryResponse[]> {
  const res = await apiGet<SummaryResponse[]>(`/api/v1/documents/${documentId}/summaries`);
  return res.data;
}

export async function summarizeDocument(
  documentId: string,
  summaryType: SummaryType,
  forceRefresh = false,
): Promise<SummaryResponse> {
  const res = await apiRequest<SummaryResponse>(`/api/v1/documents/${documentId}/summarize`, {
    method: "POST",
    body: { summary_type: summaryType, force_refresh: forceRefresh },
    timeoutMs: 130000,
  });
  return res.data;
}
