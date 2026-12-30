import { apiGet, type RequestResult } from "./client";
import type { HealthResponse } from "../types/api";

export function fetchHealth(signal?: AbortSignal): Promise<RequestResult<HealthResponse>> {
  return apiGet<HealthResponse>("/api/v1/health", { signal });
}
