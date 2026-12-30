"""Authenticated RAG conversation and grounded Q&A endpoints with verified citations."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from app.api.deps import CurrentUserDep, DbSessionDep, SettingsDep, enforce_ai_rate_limit
from app.api.v1.search import EmbedderDep
from app.models.conversation import (
    Conversation,
    ConversationDocument,
    Message,
    MessageCitation,
)
from app.models.document import Document
from app.schemas.chat import (
    AskMessageResponse,
    CitationResponse,
    ConversationDetailResponse,
    ConversationDocumentRef,
    ConversationListResponse,
    ConversationResponse,
    CreateConversationRequest,
    MessageResponse,
    SendMessageRequest,
)
from app.services.embeddings import EmbeddingError
from app.services.llm import LLMClient, LLMServiceError, get_llm_client
from app.services.rag import (
    REFUSAL_MESSAGE,
    build_rag_messages,
    has_sufficient_evidence,
    verify_and_extract_citations,
)
from app.services.retrieval import hybrid_search

logger = logging.getLogger("documind.chat")

router = APIRouter(prefix="/conversations", tags=["RAG Chat"])


def get_llm_dep(settings: SettingsDep) -> LLMClient:
    return get_llm_client(settings)


LLMDep = Annotated[LLMClient, Depends(get_llm_dep)]


def _get_owned_conversation(
    *, db: Session, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> Conversation:
    conv = db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        )
    ).scalar_one_or_none()
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return conv


def _load_conversation_docs(
    *, db: Session, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> list[Document]:
    rows = (
        db.execute(
            select(Document)
            .join(ConversationDocument, ConversationDocument.document_id == Document.id)
            .where(
                ConversationDocument.conversation_id == conversation_id,
                Document.user_id == user_id,
            )
            .order_by(asc(Document.original_filename))
        )
        .scalars()
        .all()
    )
    return list(rows)


def _doc_refs(docs: list[Document]) -> list[ConversationDocumentRef]:
    return [
        ConversationDocumentRef(
            id=d.id,
            original_filename=d.original_filename,
            status=d.status,
            page_count=d.page_count,
        )
        for d in docs
    ]


def _serialize_message(
    msg: Message,
    citations: list[MessageCitation],
    filename_map: dict[uuid.UUID, str],
) -> MessageResponse:
    return MessageResponse(
        id=msg.id,
        role=msg.role,
        content=msg.content,
        model_name=msg.model_name,
        latency_ms=msg.latency_ms,
        created_at=msg.created_at,
        citations=[
            CitationResponse(
                id=c.id,
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                original_filename=filename_map.get(c.document_id),
                page_number=c.page_number,
                snippet=c.snippet,
                relevance_score=c.relevance_score,
            )
            for c in citations
        ],
    )


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: CreateConversationRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> ConversationResponse:
    """Create a persistent conversation scoped to one or more owned, ready documents."""
    docs = (
        db.execute(
            select(Document).where(
                Document.user_id == current_user.id,
                Document.id.in_(payload.document_ids),
            )
        )
        .scalars()
        .all()
    )
    if len(docs) != len(payload.document_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more selected documents were not found.",
        )

    not_ready = [d.original_filename for d in docs if d.status != "ready"]
    if not_ready:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Document(s) still processing or failed: {', '.join(not_ready)}.",
        )

    mode = "single_document" if len(docs) == 1 else "multi_document"
    default_title = (
        docs[0].original_filename[:180]
        if len(docs) == 1
        else f"{docs[0].original_filename[:80]} + {len(docs) - 1} more"
    )
    title = payload.title.strip() if payload.title and payload.title.strip() else default_title

    conv = Conversation(
        user_id=current_user.id,
        title=title,
        mode=mode,
    )
    db.add(conv)
    db.flush()

    for d in docs:
        db.add(ConversationDocument(conversation_id=conv.id, document_id=d.id))
    db.commit()
    db.refresh(conv)

    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        mode=conv.mode,
        documents=_doc_refs(list(docs)),
        message_count=0,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> ConversationListResponse:
    """List all conversations owned by the authenticated user."""
    convs = (
        db.execute(
            select(Conversation)
            .where(Conversation.user_id == current_user.id)
            .order_by(desc(Conversation.updated_at))
        )
        .scalars()
        .all()
    )
    if not convs:
        return ConversationListResponse(items=[], total=0)

    conv_ids = [c.id for c in convs]
    counts_rows = db.execute(
        select(Message.conversation_id, func.count())
        .where(Message.user_id == current_user.id, Message.conversation_id.in_(conv_ids))
        .group_by(Message.conversation_id)
    ).all()
    count_map = {row[0]: int(row[1]) for row in counts_rows}

    link_rows = db.execute(
        select(ConversationDocument.conversation_id, Document)
        .join(Document, Document.id == ConversationDocument.document_id)
        .where(
            ConversationDocument.conversation_id.in_(conv_ids),
            Document.user_id == current_user.id,
        )
    ).all()
    docs_map: dict[uuid.UUID, list[Document]] = {cid: [] for cid in conv_ids}
    for cid, doc in link_rows:
        docs_map.setdefault(cid, []).append(doc)

    items = [
        ConversationResponse(
            id=c.id,
            title=c.title,
            mode=c.mode,
            documents=_doc_refs(docs_map.get(c.id, [])),
            message_count=count_map.get(c.id, 0),
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in convs
    ]
    return ConversationListResponse(items=items, total=len(items))


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation_detail(
    conversation_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> ConversationDetailResponse:
    """Return a conversation's linked documents, ordered messages, and verified citations."""
    conv = _get_owned_conversation(
        db=db, conversation_id=conversation_id, user_id=current_user.id
    )
    docs = _load_conversation_docs(db=db, conversation_id=conv.id, user_id=current_user.id)
    filename_map = {d.id: d.original_filename for d in docs}

    messages = (
        db.execute(
            select(Message)
            .where(Message.conversation_id == conv.id, Message.user_id == current_user.id)
            .order_by(asc(Message.created_at))
        )
        .scalars()
        .all()
    )
    citations_map: dict[uuid.UUID, list[MessageCitation]] = {}
    if messages:
        msg_ids = [m.id for m in messages]
        citation_rows = (
            db.execute(
                select(MessageCitation)
                .where(MessageCitation.message_id.in_(msg_ids))
                .order_by(desc(MessageCitation.relevance_score))
            )
            .scalars()
            .all()
        )
        for cit in citation_rows:
            citations_map.setdefault(cit.message_id, []).append(cit)

    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        mode=conv.mode,
        documents=_doc_refs(docs),
        messages=[
            _serialize_message(m, citations_map.get(m.id, []), filename_map) for m in messages
        ],
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
) -> Response:
    """Delete a user-owned conversation and cascade-delete its messages and citations."""
    conv = _get_owned_conversation(
        db=db, conversation_id=conversation_id, user_id=current_user.id
    )
    db.delete(conv)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{conversation_id}/messages",
    response_model=AskMessageResponse,
    dependencies=[Depends(enforce_ai_rate_limit)],
)
def send_message(
    conversation_id: uuid.UUID,
    payload: SendMessageRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    embedder: EmbedderDep,
    llm: LLMDep,
) -> AskMessageResponse:
    """Answer a question strictly grounded in the conversation's documents with citations."""
    conv = _get_owned_conversation(
        db=db, conversation_id=conversation_id, user_id=current_user.id
    )
    docs = _load_conversation_docs(db=db, conversation_id=conv.id, user_id=current_user.id)
    ready_docs = [d for d in docs if d.status == "ready"]
    if not ready_docs:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No ready documents remain attached to this conversation.",
        )

    filename_map = {d.id: d.original_filename for d in ready_docs}
    scoped_ids = [d.id for d in ready_docs]
    top_k = payload.top_k or settings.rag_top_k

    # 1. Hybrid retrieval (dense pgvector + sparse PostgreSQL FTS fused via RRF)
    try:
        hits = hybrid_search(
            db=db,
            user_id=current_user.id,
            query=payload.question,
            mode="hybrid",
            top_k=top_k,
            settings=settings,
            embedder=embedder,
            document_ids=scoped_ids,
        )
    except EmbeddingError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Embedding service unavailable: {exc}",
        ) from exc

    # 2. Load recent conversation history for multi-turn follow-ups
    history_pairs: list[tuple[str, str]] = []
    if settings.rag_history_turns > 0:
        recent_msgs = (
            db.execute(
                select(Message)
                .where(Message.conversation_id == conv.id, Message.user_id == current_user.id)
                .order_by(desc(Message.created_at))
                .limit(settings.rag_history_turns * 2)
            )
            .scalars()
            .all()
        )
        history_pairs = [(m.role, m.content) for m in reversed(recent_msgs)]

    # 3. Evidence gate — refuse honestly without calling LLM if nothing relevant was retrieved
    refused = False
    invalid_stripped = 0
    verified_citations = []
    model_used: str | None = None
    latency_ms: int | None = None

    if not has_sufficient_evidence(hits, min_dense_similarity=settings.rag_min_dense_similarity):
        answer_text = REFUSAL_MESSAGE
        refused = True
    else:
        messages_payload, chunk_map = build_rag_messages(
            question=payload.question,
            hits=hits,
            history=history_pairs,
            max_context_chars=settings.rag_max_context_chars,
        )
        try:
            llm_result = llm.chat(messages_payload, temperature=0.1, max_tokens=650)
        except LLMServiceError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=exc.message,
            ) from exc

        answer_text, verified_citations, stripped_labels = verify_and_extract_citations(
            answer_text=llm_result.content,
            chunk_map=chunk_map,
        )
        invalid_stripped = len(stripped_labels)
        if stripped_labels:
            logger.warning(
                "stripped_unverified_citations",
                extra={"conversation_id": str(conv.id), "labels": stripped_labels},
            )
        model_used = llm_result.model_name
        latency_ms = llm_result.latency_ms
        if "could not find sufficient evidence" in answer_text.lower():
            refused = True

    # 4. Persist user message, assistant message, and verified citations atomically
    now = datetime.now(UTC)
    user_msg = Message(
        conversation_id=conv.id,
        user_id=current_user.id,
        role="user",
        content=payload.question,
        created_at=now,
    )
    assistant_msg = Message(
        conversation_id=conv.id,
        user_id=current_user.id,
        role="assistant",
        content=answer_text,
        model_name=model_used,
        latency_ms=latency_ms,
        created_at=datetime.now(UTC),
    )
    conv.updated_at = assistant_msg.created_at
    db.add(user_msg)
    db.add(assistant_msg)
    db.flush()

    citation_rows: list[MessageCitation] = []
    for vc in verified_citations:
        row = MessageCitation(
            message_id=assistant_msg.id,
            chunk_id=vc.chunk_id,
            document_id=vc.document_id,
            page_number=vc.page_number,
            snippet=vc.snippet,
            relevance_score=vc.relevance_score,
        )
        db.add(row)
        citation_rows.append(row)

    db.commit()
    db.refresh(user_msg)
    db.refresh(assistant_msg)
    for row in citation_rows:
        db.refresh(row)

    return AskMessageResponse(
        conversation_id=conv.id,
        user_message=_serialize_message(user_msg, [], filename_map),
        assistant_message=_serialize_message(assistant_msg, citation_rows, filename_map),
        grounded=bool(verified_citations) and not refused,
        refused=refused,
        retrieved_chunks_count=len(hits),
        invalid_citations_stripped=invalid_stripped,
    )
