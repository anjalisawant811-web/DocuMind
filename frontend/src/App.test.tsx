import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { setAccessToken } from "./api/client";
import { AuthProvider } from "./context/AuthContext";
import { ThemeProvider } from "./context/ThemeContext";
import type {
  AskMessageResponse,
  AuthResponse,
  ConversationDetailResponse,
  ConversationListResponse,
  DocumentListResponse,
  HealthResponse,
  SearchResponse,
} from "./types/api";

const MOCK_AUTH: AuthResponse = {
  access_token: "mock-jwt-token",
  token_type: "bearer",
  expires_in: 900,
  user: {
    id: "user-1",
    email: "alice@example.com",
    full_name: "Alice Engineer",
    is_active: true,
    created_at: "2026-12-29T10:00:00Z",
  },
};

const MOCK_DOCS: DocumentListResponse = {
  items: [
    {
      id: "doc-1",
      original_filename: "vendor_contract.pdf",
      content_hash: "abc123",
      file_size_bytes: 20480,
      page_count: 4,
      status: "ready",
      error_code: null,
      error_message: null,
      created_at: "2026-12-29T10:00:00Z",
      updated_at: "2026-12-29T10:01:00Z",
      latest_job: {
        id: "job-1",
        status: "ready",
        progress_percent: 100,
        current_step: "completed",
        retry_count: 0,
        error_message: null,
        started_at: "2026-12-29T10:00:01Z",
        completed_at: "2026-12-29T10:01:00Z",
      },
    },
  ],
  total: 1,
  limit: 100,
  offset: 0,
};

const MOCK_HEALTH: HealthResponse = {
  status: "ok",
  service: "DocuMind AI",
  version: "0.1.0",
  environment: "development",
  python_version: "3.11.15",
  uptime_seconds: 12,
  timestamp: "2026-12-29T10:00:00Z",
  request_id: "req-1",
  configured_llm_model: "qwen2.5:7b",
  configured_embedding_model: "BAAI/bge-small-en-v1.5",
  dependencies: [
    { name: "ollama", status: "ok", latency_ms: 15, detail: "3 models", models: ["qwen2.5:7b"] },
  ],
};

const MOCK_SEARCH: SearchResponse = {
  query: "early termination",
  mode: "hybrid",
  total_results: 1,
  rrf_k: 60,
  latency_ms: 35.2,
  results: [
    {
      chunk_id: "chunk-1",
      document_id: "doc-1",
      original_filename: "vendor_contract.pdf",
      page_number: 2,
      chunk_index: 1,
      content: "Early termination fee is 25% of the remaining annual balance.",
      snippet: "Early termination fee is 25% of the remaining annual balance.",
      score: 0.032787,
      dense_rank: 1,
      dense_similarity: 0.81,
      sparse_rank: 1,
      sparse_score: 0.12,
      match_sources: ["dense", "sparse"],
    },
  ],
};

const MOCK_CONV_LIST: ConversationListResponse = {
  items: [
    {
      id: "conv-1",
      title: "Contract Review",
      mode: "single_document",
      documents: [{ id: "doc-1", original_filename: "vendor_contract.pdf", status: "ready", page_count: 4 }],
      message_count: 0,
      created_at: "2026-12-29T10:00:00Z",
      updated_at: "2026-12-29T10:00:00Z",
    },
  ],
  total: 1,
};

const MOCK_CONV_DETAIL: ConversationDetailResponse = {
  id: "conv-1",
  title: "Contract Review",
  mode: "single_document",
  documents: [{ id: "doc-1", original_filename: "vendor_contract.pdf", status: "ready", page_count: 4 }],
  messages: [],
  created_at: "2026-12-29T10:00:00Z",
  updated_at: "2026-12-29T10:00:00Z",
};

const MOCK_ASK: AskMessageResponse = {
  conversation_id: "conv-1",
  user_message: {
    id: "m-1",
    role: "user",
    content: "What is the termination fee?",
    model_name: null,
    latency_ms: null,
    created_at: "2026-12-29T10:02:00Z",
    citations: [],
  },
  assistant_message: {
    id: "m-2",
    role: "assistant",
    content: "The early termination fee is 25% of the remaining annual balance [C1].",
    model_name: "qwen2.5:7b",
    latency_ms: 4200,
    created_at: "2026-12-29T10:02:04Z",
    citations: [
      {
        id: "cit-1",
        chunk_id: "chunk-1",
        document_id: "doc-1",
        original_filename: "vendor_contract.pdf",
        page_number: 2,
        snippet: "Early termination fee is 25%.",
        relevance_score: 0.032,
      },
    ],
  },
  grounded: true,
  refused: false,
  retrieved_chunks_count: 1,
  invalid_citations_stripped: 0,
};

function renderApp() {
  return render(
    <ThemeProvider>
      <AuthProvider>
        <App />
      </AuthProvider>
    </ThemeProvider>,
  );
}

describe("DocuMind AI Frontend (Phase 8)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    setAccessToken(null);
    window.localStorage.clear();
    document.documentElement.classList.remove("dark");
  });

  it("renders AuthPage when unauthenticated and shows honest login error on 401", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/auth/refresh")) {
          return Promise.resolve(new Response(JSON.stringify({ error: { message: "No cookie" } }), { status: 401 }));
        }
        return Promise.resolve(
          new Response(JSON.stringify({ error: { message: "Invalid email or password." } }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }),
    );

    const user = userEvent.setup();
    renderApp();

    expect(await screen.findByText(/sign in to your workspace/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/email address/i), "alice@example.com");
    await user.type(screen.getByLabelText(/password/i), "WrongPass1");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");

    await user.click(screen.getByRole("button", { name: /switch to dark mode/i }));
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("signs in, shows real dashboard metrics, runs hybrid search, and jumps to PDF page preview", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string, init?: RequestInit) => {
        if (url.includes("/auth/refresh")) {
          return Promise.resolve(new Response("{}", { status: 401 }));
        }
        if (url.includes("/auth/login")) {
          return Promise.resolve(new Response(JSON.stringify(MOCK_AUTH), { status: 200 }));
        }
        if (url.includes("/api/v1/health")) {
          return Promise.resolve(new Response(JSON.stringify(MOCK_HEALTH), { status: 200 }));
        }
        if (url.includes("/api/v1/documents/doc-1/content")) {
          return Promise.resolve(
            new Response(new Blob(["%PDF-1.4"], { type: "application/pdf" }), { status: 200 }),
          );
        }
        if (url.includes("/api/v1/documents/doc-1/summaries")) {
          return Promise.resolve(new Response("[]", { status: 200 }));
        }
        if (url.includes("/api/v1/documents")) {
          return Promise.resolve(new Response(JSON.stringify(MOCK_DOCS), { status: 200 }));
        }
        if (url.includes("/api/v1/search")) {
          return Promise.resolve(new Response(JSON.stringify(MOCK_SEARCH), { status: 200 }));
        }
        if (url.includes("/api/v1/conversations/conv-1/messages") && init?.method === "POST") {
          return Promise.resolve(new Response(JSON.stringify(MOCK_ASK), { status: 200 }));
        }
        if (url.includes("/api/v1/conversations/conv-1")) {
          return Promise.resolve(new Response(JSON.stringify(MOCK_CONV_DETAIL), { status: 200 }));
        }
        if (url.includes("/api/v1/conversations")) {
          return Promise.resolve(new Response(JSON.stringify(MOCK_CONV_LIST), { status: 200 }));
        }
        return Promise.resolve(new Response("{}", { status: 404 }));
      }),
    );

    const user = userEvent.setup();
    renderApp();

    await screen.findByText(/sign in to your workspace/i);
    await user.type(screen.getByLabelText(/email address/i), "alice@example.com");
    await user.type(screen.getByLabelText(/password/i), "StrongPassword1");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByText("Alice Engineer")).toBeInTheDocument();
    expect(await screen.findByText("vendor_contract.pdf")).toBeInTheDocument();
    expect(screen.getByText("4 indexed pages")).toBeInTheDocument();

    // Navigate to Hybrid Search and open cited page 2 in preview drawer.
    await user.click(screen.getByRole("button", { name: /hybrid search/i }));
    await user.type(screen.getByPlaceholderText(/search concepts/i), "early termination");
    await user.click(screen.getByRole("button", { name: /^search$/i }));

    expect(await screen.findByText(/Open Page 2/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Open Page 2/i }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("Opened at page 2");
    await user.click(screen.getByRole("button", { name: /close preview drawer/i }));

    // Navigate to RAG Chat, send question, verify grounded badge & clickable citation chip.
    await user.click(screen.getByRole("button", { name: /rag chat/i }));
    await user.click(await screen.findByRole("button", { name: /^contract review/i }));
    await user.type(
      screen.getByPlaceholderText(/ask a grounded question/i),
      "What is the termination fee?",
    );
    await user.click(screen.getByRole("button", { name: /send message/i }));

    await waitFor(() =>
      expect(screen.getByText(/early termination fee is 25%/i)).toBeInTheDocument(),
    );
    expect(screen.getByText("Grounded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /\[C1\].*p\.2/i })).toBeInTheDocument();
  });
});
