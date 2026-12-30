import { apiGet, apiRequest } from "./client";
import type {
  AskMessageResponse,
  ConversationDetailResponse,
  ConversationListResponse,
  ConversationResponse,
} from "../types/api";

export async function listConversations(): Promise<ConversationListResponse> {
  const res = await apiGet<ConversationListResponse>("/api/v1/conversations");
  return res.data;
}

export async function createConversation(payload: {
  document_ids: string[];
  title?: string;
}): Promise<ConversationResponse> {
  const res = await apiRequest<ConversationResponse>("/api/v1/conversations", {
    method: "POST",
    body: payload,
  });
  return res.data;
}

export async function getConversationDetail(
  conversationId: string,
): Promise<ConversationDetailResponse> {
  const res = await apiGet<ConversationDetailResponse>(
    `/api/v1/conversations/${conversationId}`,
  );
  return res.data;
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await apiRequest<void>(`/api/v1/conversations/${conversationId}`, {
    method: "DELETE",
    responseType: "void",
  });
}

export async function sendConversationMessage(
  conversationId: string,
  question: string,
): Promise<AskMessageResponse> {
  const res = await apiRequest<AskMessageResponse>(
    `/api/v1/conversations/${conversationId}/messages`,
    {
      method: "POST",
      body: { question },
      timeoutMs: 140000,
    },
  );
  return res.data;
}
