import type { ApiErrorEnvelope } from "../types/api";

const RAW_BASE = import.meta.env.VITE_API_BASE_URL ?? "";
export const API_BASE_URL = RAW_BASE.replace(/\/+$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;

  constructor(
    message: string,
    status: number,
    code = "API_ERROR",
    requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export interface RequestResult<T> {
  data: T;
  latencyMs: number;
  requestId: string | null;
}

// In-memory access token only (never persisted in localStorage to mitigate XSS theft).
let accessToken: string | null = null;
let refreshHandler: (() => Promise<string | null>) | null = null;
let inflightRefresh: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function setRefreshHandler(handler: (() => Promise<string | null>) | null): void {
  refreshHandler = handler;
}

async function runSingleFlightRefresh(): Promise<string | null> {
  if (!refreshHandler) return null;
  if (!inflightRefresh) {
    inflightRefresh = refreshHandler().finally(() => {
      inflightRefresh = null;
    });
  }
  return inflightRefresh;
}

function formatErrorMessage(body: ApiErrorEnvelope | null, status: number): string {
  const err = body?.error;
  if (!err) return `Request failed with status ${status}`;
  if (Array.isArray(err.details) && err.details.length > 0) {
    const first = err.details[0];
    if (first && typeof first === "object" && "msg" in first && typeof first.msg === "string") {
      return first.msg.replace(/^Value error,\s*/i, "");
    }
  }
  return err.message ?? `Request failed with status ${status}`;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  formData?: FormData;
  auth?: boolean;
  timeoutMs?: number;
  signal?: AbortSignal;
  responseType?: "json" | "blob" | "void";
  retryOn401?: boolean;
}

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
): Promise<RequestResult<T>> {
  const {
    method = "GET",
    body,
    formData,
    auth = true,
    timeoutMs = 15000,
    signal,
    responseType = "json",
    retryOn401 = true,
  } = options;

  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  const forwardAbort = () => controller.abort();
  signal?.addEventListener("abort", forwardAbort);

  const headers: Record<string, string> = {};
  if (responseType !== "blob") {
    headers.Accept = "application/json";
  }
  if (body !== undefined && !formData) {
    headers["Content-Type"] = "application/json";
  }
  if (auth && accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  const url = `${API_BASE_URL}${path}`;
  const start = performance.now();

  try {
    const response = await fetch(url, {
      method,
      headers,
      body: formData ?? (body !== undefined ? JSON.stringify(body) : undefined),
      credentials: "include",
      signal: controller.signal,
    });
    const latencyMs = Math.round((performance.now() - start) * 10) / 10;
    const headerRequestId = response.headers.get("X-Request-ID");

    if (response.status === 401 && auth && retryOn401 && !path.includes("/auth/refresh")) {
      const nextToken = await runSingleFlightRefresh();
      if (nextToken) {
        return await apiRequest<T>(path, { ...options, retryOn401: false });
      }
    }

    if (!response.ok) {
      let parsed: ApiErrorEnvelope | null = null;
      let code = `HTTP_${response.status}`;
      let reqId = headerRequestId;
      try {
        parsed = (await response.json()) as ApiErrorEnvelope;
        if (parsed.error?.code) code = parsed.error.code;
        if (parsed.error?.request_id) reqId = parsed.error.request_id;
      } catch {
        // Keep status-derived fallback when server body is non-JSON.
      }
      throw new ApiError(formatErrorMessage(parsed, response.status), response.status, code, reqId);
    }

    if (responseType === "void" || response.status === 204) {
      return { data: undefined as T, latencyMs, requestId: headerRequestId };
    }
    if (responseType === "blob") {
      const blob = await response.blob();
      return { data: blob as T, latencyMs, requestId: headerRequestId };
    }

    const data = (await response.json()) as T;
    return { data, latencyMs, requestId: headerRequestId };
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(
        "Request timed out or was cancelled while contacting the backend.",
        0,
        "TIMEOUT_OR_ABORT",
      );
    }
    throw new ApiError(
      "Unable to reach the DocuMind API. Verify the FastAPI server is running on port 8000.",
      0,
      "NETWORK_ERROR",
    );
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener("abort", forwardAbort);
  }
}

export function apiGet<T>(
  path: string,
  options: Omit<RequestOptions, "method" | "body" | "formData"> = {},
): Promise<RequestResult<T>> {
  return apiRequest<T>(path, { ...options, method: "GET" });
}
