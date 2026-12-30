import { apiRequest } from "./client";
import type { SearchMode, SearchResponse } from "../types/api";

export async function searchDocuments(payload: {
  query: string;
  mode: SearchMode;
  document_ids?: string[];
  top_k?: number;
}): Promise<SearchResponse> {
  const res = await apiRequest<SearchResponse>("/api/v1/search", {
    method: "POST",
    body: payload,
    timeoutMs: 45000,
  });
  return res.data;
}
