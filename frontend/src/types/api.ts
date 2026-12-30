export type DependencyState = "ok" | "unavailable" | "not_configured";

export interface DependencyStatus {
  name: string;
  status: DependencyState;
  latency_ms: number | null;
  detail: string | null;
  models: string[];
}

export interface HealthResponse {
  status: "ok" | "degraded";
  service: string;
  version: string;
  environment: string;
  python_version: string;
  uptime_seconds: number;
  timestamp: string;
  request_id: string | null;
  configured_llm_model: string;
  configured_embedding_model: string;
  dependencies: DependencyStatus[];
}

export interface ApiErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    request_id?: string | null;
    details?: Array<{ loc?: (string | number)[]; msg?: string; type?: string }> | unknown;
  };
}

export interface UserResponse {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: UserResponse;
}

export type DocumentLifecycleStatus =
  | "pending"
  | "extracting"
  | "chunking"
  | "embedding"
  | "chunked"
  | "ready"
  | "failed";

export interface ProcessingJobSummary {
  id: string;
  status: string;
  progress_percent: number;
  current_step: string;
  retry_count: number;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface DocumentResponse {
  id: string;
  original_filename: string;
  content_hash: string;
  file_size_bytes: number;
  page_count: number;
  status: DocumentLifecycleStatus | string;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  latest_job: ProcessingJobSummary | null;
}

export interface DocumentListResponse {
  items: DocumentResponse[];
  total: number;
  limit: number;
  offset: number;
}

export interface DocumentUploadItemResult {
  filename: string;
  outcome: "accepted" | "duplicate" | "rejected";
  document: DocumentResponse | null;
  error_code: string | null;
  error_message: string | null;
}

export interface DocumentUploadBatchResponse {
  accepted_count: number;
  duplicate_count: number;
  rejected_count: number;
  results: DocumentUploadItemResult[];
}

export interface DocumentStatusResponse {
  document_id: string;
  status: string;
  page_count: number;
  chunk_count: number;
  error_code: string | null;
  error_message: string | null;
  latest_job: ProcessingJobSummary | null;
}

export type SearchMode = "hybrid" | "semantic" | "keyword";

export interface SearchResultItem {
  chunk_id: string;
  document_id: string;
  original_filename: string;
  page_number: number;
  chunk_index: number;
  content: string;
  snippet: string;
  score: number;
  dense_rank: number | null;
  dense_similarity: number | null;
  sparse_rank: number | null;
  sparse_score: number | null;
  match_sources: Array<"dense" | "sparse">;
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  total_results: number;
  rrf_k: number;
  latency_ms: number;
  results: SearchResultItem[];
}

export interface ConversationDocumentRef {
  id: string;
  original_filename: string;
  status: string;
  page_count: number;
}

export interface ConversationResponse {
  id: string;
  title: string;
  mode: "single_document" | "multi_document" | string;
  documents: ConversationDocumentRef[];
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationListResponse {
  items: ConversationResponse[];
  total: number;
}

export interface CitationResponse {
  id: string;
  chunk_id: string;
  document_id: string;
  original_filename: string | null;
  page_number: number;
  snippet: string;
  relevance_score: number;
}

export interface MessageResponse {
  id: string;
  role: "user" | "assistant" | string;
  content: string;
  model_name: string | null;
  latency_ms: number | null;
  created_at: string;
  citations: CitationResponse[];
}

export interface ConversationDetailResponse {
  id: string;
  title: string;
  mode: string;
  documents: ConversationDocumentRef[];
  messages: MessageResponse[];
  created_at: string;
  updated_at: string;
}

export interface AskMessageResponse {
  conversation_id: string;
  user_message: MessageResponse;
  assistant_message: MessageResponse;
  grounded: boolean;
  refused: boolean;
  retrieved_chunks_count: number;
  invalid_citations_stripped: number;
}

export type SummaryType = "short" | "detailed" | "key_points";

export interface SummaryResponse {
  id: string;
  document_id: string;
  summary_type: SummaryType;
  summary_text: string;
  model_name: string;
  cached: boolean;
  created_at: string;
}
