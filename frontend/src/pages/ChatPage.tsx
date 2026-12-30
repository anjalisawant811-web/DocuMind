import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import {
  AlertCircle,
  BookOpen,
  Bot,
  CheckCircle2,
  FileText,
  Loader2,
  MessageSquare,
  Plus,
  Send,
  ShieldAlert,
  Trash2,
  User,
} from "lucide-react";
import {
  createConversation,
  deleteConversation,
  getConversationDetail,
  listConversations,
  sendConversationMessage,
} from "../api/chat";
import { ApiError } from "../api/client";
import { listDocuments } from "../api/documents";
import type { PreviewTarget } from "../components/PdfPreviewDrawer";
import type {
  ConversationDetailResponse,
  ConversationResponse,
  DocumentResponse,
} from "../types/api";

export function ChatPage({
  onPreview,
  pendingDocId,
  onClearPendingDoc,
}: {
  onPreview: (target: PreviewTarget) => void;
  pendingDocId: string | null;
  onClearPendingDoc: () => void;
}) {
  const [conversations, setConversations] = useState<ConversationResponse[]>([]);
  const [readyDocs, setReadyDocs] = useState<DocumentResponse[]>([]);
  const [activeConv, setActiveConv] = useState<ConversationDetailResponse | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [showNewModal, setShowNewModal] = useState(false);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [newTitle, setNewTitle] = useState("");
  const [creating, setCreating] = useState(false);

  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  const refreshSidebar = useCallback(async () => {
    try {
      const [convRes, docRes] = await Promise.all([
        listConversations(),
        listDocuments({ status: "ready", limit: 100 }),
      ]);
      setConversations(convRes.items);
      setReadyDocs(docRes.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load conversations.");
    } finally {
      setLoadingList(false);
    }
  }, []);

  const openConversation = useCallback(async (conversationId: string) => {
    setLoadingDetail(true);
    setError(null);
    try {
      const detail = await getConversationDetail(conversationId);
      setActiveConv(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load conversation history.");
    } finally {
      setLoadingDetail(false);
    }
  }, []);

  useEffect(() => {
    void refreshSidebar();
  }, [refreshSidebar]);

  useEffect(() => {
    if (!pendingDocId) return;
    setSelectedDocIds([pendingDocId]);
    setNewTitle("");
    setShowNewModal(true);
    onClearPendingDoc();
  }, [pendingDocId, onClearPendingDoc]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [activeConv?.messages.length, sending]);

  const handleCreate = async () => {
    if (selectedDocIds.length === 0) return;
    setCreating(true);
    setError(null);
    try {
      const created = await createConversation({
        document_ids: selectedDocIds,
        title: newTitle.trim() || undefined,
      });
      setShowNewModal(false);
      setSelectedDocIds([]);
      setNewTitle("");
      await refreshSidebar();
      await openConversation(created.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create conversation.");
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (convId: string) => {
    if (!window.confirm("Delete this conversation and its history?")) return;
    try {
      await deleteConversation(convId);
      if (activeConv?.id === convId) setActiveConv(null);
      await refreshSidebar();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete conversation.");
    }
  };

  const handleSend = async () => {
    if (!activeConv || sending || question.trim().length < 2) return;
    const text = question.trim();
    setQuestion("");
    setSending(true);
    setError(null);
    try {
      const res = await sendConversationMessage(activeConv.id, text);
      setActiveConv((prev) =>
        prev
          ? {
              ...prev,
              messages: [...prev.messages, res.user_message, res.assistant_message],
            }
          : prev,
      );
      await refreshSidebar();
    } catch (err) {
      setQuestion(text);
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to get an AI response. Confirm Ollama is running.",
      );
    } finally {
      setSending(false);
    }
  };

  const onComposerKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    }
  };

  const toggleDocId = (id: string) => {
    setSelectedDocIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  return (
    <div className="flex h-[calc(100vh-8rem)] min-h-[540px] flex-col gap-4 lg:flex-row">
      <aside className="flex w-full shrink-0 flex-col rounded-2xl border border-slate-200 bg-white lg:w-72 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 className="text-sm font-semibold">Conversations</h2>
          <button
            type="button"
            onClick={() => {
              setSelectedDocIds([]);
              setNewTitle("");
              setShowNewModal(true);
            }}
            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500"
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
            New
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-2">
          {loadingList ? (
            <div className="flex items-center justify-center py-8 text-xs text-slate-500">
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              Loading…
            </div>
          ) : conversations.length === 0 ? (
            <p className="px-3 py-8 text-center text-xs text-slate-500 dark:text-slate-400">
              No chats yet. Click <strong>New</strong> to chat with one or more ready PDFs.
            </p>
          ) : (
            <ul className="space-y-1">
              {conversations.map((c) => {
                const isActive = activeConv?.id === c.id;
                return (
                  <li key={c.id} className="group flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => void openConversation(c.id)}
                      className={`min-w-0 flex-1 rounded-lg px-3 py-2 text-left transition ${
                        isActive
                          ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200"
                          : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                      }`}
                    >
                      <p className="truncate text-xs font-semibold">{c.title}</p>
                      <p className="mt-0.5 text-[11px] opacity-75">
                        {c.documents.length} doc{c.documents.length === 1 ? "" : "s"} ·{" "}
                        {c.message_count} msg{c.message_count === 1 ? "" : "s"}
                      </p>
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDelete(c.id)}
                      aria-label={`Delete conversation ${c.title}`}
                      className="rounded-lg p-1.5 text-slate-400 opacity-70 hover:bg-rose-50 hover:text-rose-600 hover:opacity-100 dark:hover:bg-rose-500/10"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </aside>

      <section className="flex min-w-0 flex-1 flex-col rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        {!activeConv ? (
          <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-500/15 dark:text-indigo-300">
              <MessageSquare className="h-6 w-6" aria-hidden="true" />
            </div>
            <h2 className="mt-4 text-lg font-semibold">Grounded RAG Chat</h2>
            <p className="mt-1 max-w-md text-sm text-slate-500 dark:text-slate-400">
              Select an existing conversation or start a new single- or multi-document chat with
              verified page-level citations.
            </p>
            <button
              type="button"
              onClick={() => setShowNewModal(true)}
              className="mt-5 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
              Start Conversation
            </button>
          </div>
        ) : (
          <>
            <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3 dark:border-slate-800">
              <div className="min-w-0">
                <h2 className="truncate text-sm font-semibold">{activeConv.title}</h2>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {activeConv.documents.map((d) => (
                    <span
                      key={d.id}
                      className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                    >
                      <FileText className="h-3 w-3" aria-hidden="true" />
                      {d.original_filename}
                    </span>
                  ))}
                </div>
              </div>
              <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-[11px] font-medium text-indigo-700 dark:bg-indigo-500/20 dark:text-indigo-200">
                {activeConv.mode === "multi_document" ? "Multi-Document" : "Single Document"}
              </span>
            </header>

            <div className="flex-1 space-y-4 overflow-y-auto p-5">
              {loadingDetail ? (
                <div className="flex items-center justify-center py-12 text-sm text-slate-500">
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  Loading history…
                </div>
              ) : activeConv.messages.length === 0 ? (
                <p className="py-12 text-center text-sm text-slate-500 dark:text-slate-400">
                  Ask anything about the attached document(s). Unsupported questions will be
                  honestly refused.
                </p>
              ) : (
                activeConv.messages.map((msg) => {
                  const isUser = msg.role === "user";
                  const isRefusal = msg.content.toLowerCase().includes("could not find sufficient evidence");
                  return (
                    <div
                      key={msg.id}
                      className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
                    >
                      {!isUser && (
                        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-600 text-white">
                          <Bot className="h-4 w-4" aria-hidden="true" />
                        </div>
                      )}

                      <div
                        className={`max-w-[82%] space-y-2 rounded-2xl px-4 py-3 text-sm ${
                          isUser
                            ? "bg-indigo-600 text-white"
                            : "border border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-100"
                        }`}
                      >
                        {!isUser && (
                          <div className="flex flex-wrap items-center gap-2 text-[11px]">
                            {isRefusal ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800 dark:bg-amber-500/20 dark:text-amber-300">
                                <ShieldAlert className="h-3 w-3" aria-hidden="true" />
                                Insufficient Evidence
                              </span>
                            ) : msg.citations.length > 0 ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2 py-0.5 font-medium text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300">
                                <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                                Grounded
                              </span>
                            ) : null}
                            {msg.model_name && (
                              <span className="font-mono text-slate-500 dark:text-slate-400">
                                {msg.model_name}
                                {msg.latency_ms ? ` · ${(msg.latency_ms / 1000).toFixed(1)}s` : ""}
                              </span>
                            )}
                          </div>
                        )}

                        <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>

                        {!isUser && msg.citations.length > 0 && (
                          <div className="border-t border-slate-200 pt-2.5 dark:border-slate-700">
                            <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                              Verified Sources
                            </p>
                            <div className="flex flex-wrap gap-1.5">
                              {msg.citations.map((cit, idx) => (
                                <button
                                  key={cit.id}
                                  type="button"
                                  onClick={() =>
                                    onPreview({
                                      documentId: cit.document_id,
                                      filename: cit.original_filename ?? "Document",
                                      pageNumber: cit.page_number,
                                      status: "ready",
                                    })
                                  }
                                  title={cit.snippet}
                                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-xs font-medium text-indigo-700 transition hover:bg-indigo-50 dark:border-indigo-500/40 dark:bg-slate-900 dark:text-indigo-300 dark:hover:bg-indigo-500/15"
                                >
                                  <BookOpen className="h-3 w-3 shrink-0" aria-hidden="true" />
                                  <span className="font-mono">[C{idx + 1}]</span>
                                  <span className="max-w-[140px] truncate">
                                    {cit.original_filename ?? "PDF"}
                                  </span>
                                  <span className="font-mono">p.{cit.page_number}</span>
                                </button>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>

                      {isUser && (
                        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                          <User className="h-4 w-4" aria-hidden="true" />
                        </div>
                      )}
                    </div>
                  );
                })
              )}

              {sending && (
                <div className="flex items-center gap-3">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
                    <Bot className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <div className="inline-flex items-center gap-2 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                    Searching documents &amp; generating grounded answer…
                  </div>
                </div>
              )}
              <div ref={bottomRef} />
            </div>

            {error && (
              <div
                role="alert"
                className="mx-5 mb-2 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200"
              >
                <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span>{error}</span>
              </div>
            )}

            <div className="border-t border-slate-200 p-4 dark:border-slate-800">
              <div className="flex items-end gap-2">
                <textarea
                  rows={2}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  onKeyDown={onComposerKeyDown}
                  placeholder="Ask a grounded question… (Enter to send, Shift+Enter for newline)"
                  className="flex-1 resize-none rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-950"
                />
                <button
                  type="button"
                  disabled={sending || question.trim().length < 2}
                  onClick={() => void handleSend()}
                  aria-label="Send message"
                  className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-xs transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <Send className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          </>
        )}
      </section>

      {showNewModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="New conversation"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900">
            <h3 className="text-base font-semibold">New RAG Conversation</h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              Choose one document or multiple ready documents to query together.
            </p>

            <input
              type="text"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="Optional title…"
              className="mt-4 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-slate-700 dark:bg-slate-950"
            />

            <div className="mt-4 max-h-56 space-y-1.5 overflow-y-auto">
              {readyDocs.length === 0 ? (
                <p className="rounded-lg bg-slate-50 p-4 text-center text-xs text-slate-500 dark:bg-slate-800">
                  No ready documents yet. Upload and finish processing a PDF first.
                </p>
              ) : (
                readyDocs.map((doc) => {
                  const checked = selectedDocIds.includes(doc.id);
                  return (
                    <label
                      key={doc.id}
                      className={`flex cursor-pointer items-center gap-2.5 rounded-lg border px-3 py-2 text-sm transition ${
                        checked
                          ? "border-indigo-500 bg-indigo-50 dark:border-indigo-400 dark:bg-indigo-500/15"
                          : "border-slate-200 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleDocId(doc.id)}
                        className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                      />
                      <span className="truncate font-medium">{doc.original_filename}</span>
                      <span className="ml-auto text-xs text-slate-400">{doc.page_count}p</span>
                    </label>
                  );
                })
              )}
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowNewModal(false)}
                className="rounded-lg border border-slate-200 px-3.5 py-2 text-sm font-medium hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={creating || selectedDocIds.length === 0}
                onClick={() => void handleCreate()}
                className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {creating && <Loader2 className="h-4 w-4 animate-spin" />}
                Create Chat
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
