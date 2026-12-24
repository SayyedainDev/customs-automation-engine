"""API for the general Pakistan Customs Assistant.

Supersedes ``/api/v1/assistant/regulatory/chat`` for conversational
questions - see docs/CUSTOMS_CHATBOT_ARCHITECTURE.md sections 11 and 13.
The old assistant router (``api/routes/assistant.py``) is untouched: its
``/guidance`` and ``/shipments/{id}/chat`` endpoints still serve the
deterministic textile compliance engine, which this does not replace.

On streaming: ``POST /messages`` with ``stream: true`` (the default) opens
an SSE connection. Pipeline stages flush in real time as each stage begins,
while the generated answer text stays held back until ``output_guard`` and
``groundedness_verifier`` approve it (see ``generation/answerer.py``). Once
verified, the finished safe answer streams in word-chunks for a responsive UI.
"""

from __future__ import annotations

import json
import logging
import queue
import threading
from collections.abc import Generator
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import case, select
from sqlalchemy.orm import Session

from app.core.database import get_db_session
from app.models.customs_chat import ChatConversation, ChatTurn
from app.schemas.customs_chat import (
    ChatMessageRequest,
    ChatMessageResponse,
    ChecklistDocumentSchema,
    ChecklistToolSchema,
    ConversationHistoryResponse,
    ConversationTurnSchema,
    CoverageResponse,
    FeedbackRequest,
    SourceSchema,
    TariffLookupSchema,
)
from app.services.customs_chat import config as chat_config
from app.services.customs_chat.contracts import ChatTurnResult
from app.services.customs_chat.memory.history import record_feedback
from app.services.customs_chat.pipeline import answer_customs_question
from app.services.assistant.scopes import get_knowledge_corpus_scope
from app.services.regulatory.source_kinds import get_corpus_snapshot_date

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/customs-chat", tags=["Customs Assistant"])

#: Documents this build cannot yet answer well - a static reflection of
#: docs/CUSTOMS_CHATBOT_ARCHITECTURE.md section 2.4's acquisition list, shown
#: on /coverage so a user can discover the corpus's limits from one page
#: rather than one refusal at a time.
_KNOWN_GAPS = [
    "Import Policy Order 2022 middle HS-code Annex tables (pages 31-480; operative "
    "clauses 1-22, Appendix-A banned items, and Appendices E-O are indexed)",
    "Full Pakistan Customs Tariff as retrievable narrative text (only textile chapters "
    "50-63 and Fifth Schedule concessions are chunked for retrieval; all 7,591 FY2025-26 "
    "tariff lines across Chapters 1-99 are searchable via structured HS-code or product-name lookup)",
    "Individual FBR Valuation Rulings (general Customs Valuation Rules in Customs Rules "
    "2001 are indexed, not commodity-specific Valuation Rulings)",
    "Post-2009 amendments to Textile Duty Drawback SRO 209(I)/2009 (base SRO 209(I)/2009 "
    "is indexed as historical reference; confirm current amended schedule rates with FBR)",
    "Sales tax and income tax schedules at the import stage (standard baseline rates are "
    "illustrative only; confirm exact SRO exemptions with FBR)",
    "Live NBP daily customs exchange-rate feeds",
]


def _citations_to_schema(citations) -> list[SourceSchema]:  # type: ignore[no-untyped-def]
    return [
        SourceSchema(
            document=c.document,
            reference=c.reference,
            source_kind=c.source_kind,
            kind_label=c.kind_label,
            is_official=c.is_official,
            currency_status=c.currency_status,
            excerpt=c.excerpt,
            url=c.url,
        )
        for c in citations
    ]


def _checklist_tool_to_schema(tool) -> ChecklistToolSchema | None:  # type: ignore[no-untyped-def]
    if tool is None:
        return None
    return ChecklistToolSchema(
        pct_code=tool.pct_code,
        product=tool.product,
        destination=tool.destination,
        required_documents=[
            ChecklistDocumentSchema(display_name=d.display_name, requirement=d.requirement, condition=d.condition)
            for d in tool.required_documents
        ],
        conditional_documents=[
            ChecklistDocumentSchema(display_name=d.display_name, requirement=d.requirement, condition=d.condition)
            for d in tool.conditional_documents
        ],
    )


def _tariff_lookup_to_schema(result) -> TariffLookupSchema | None:  # type: ignore[no-untyped-def]
    if result is None:
        return None
    return TariffLookupSchema(
        query_code=result.query_code,
        matched=result.matched,
        exact=result.exact,
        hs_code=result.hs_code,
        description=result.description,
        customs_duty_pct=result.customs_duty_pct,
        source_page=result.source_page,
        tariff_year=result.tariff_year,
        needs_review=result.needs_review,
        candidates=list(result.candidates),
        cascading_tax_breakdown=result.cascading_tax_breakdown,
    )


def _to_response(result: ChatTurnResult) -> ChatMessageResponse:
    return ChatMessageResponse(
        conversation_id=result.conversation_id,
        message_id=result.message_id,
        answer=result.answer,
        mode=result.mode,
        evidence_band=result.evidence_band,
        scope_intent=result.scope_intent,
        sources=_citations_to_schema(result.citations),
        confidence=result.confidence,
        follow_ups=list(result.follow_ups),
        disclaimer=result.disclaimer,
        latency_ms=result.latency_ms,
        checklist_tool=_checklist_tool_to_schema(result.checklist_tool),
        tariff_lookup=_tariff_lookup_to_schema(result.tariff_lookup),
    )


_STAGE_LABELS: dict[str, str] = {
    "input_guard": "Checking question safety",
    "scope_router": "Confirming customs scope",
    "query_rewriter": "Interpreting question",
    "shipment_context_lookup": "Loading shipment records",
    "shipment_evidence_retrieval": "Checking shipment evidence",
    "checklist_tool": "Running compliance checklist",
    "tariff_lookup": "Looking up tariff schedule",
    "hybrid_retrieval": "Searching regulatory sources",
    "answer_generation": "Drafting answer",
    "output_guard": "Verifying numbers and claims",
    "groundedness_verifier": "Double-checking source citations",
}


def _stage_label(stage: str) -> str:
    return _STAGE_LABELS.get(stage) or (stage.replace("_", " ").capitalize())


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


#: Word-count per paced SSE token event. Small enough to still read as a
#: live typing effect, large enough that a long answer is not hundreds of
#: individual SSE frames.
_STREAM_CHUNK_WORDS = 6


def _stream_live_turn(
    db: Session, payload: ChatMessageRequest
) -> Generator[str, None, None]:
    event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
    bind = db.get_bind()

    def run_pipeline() -> None:
        try:
            with Session(
                bind=bind,
                autoflush=False,
                expire_on_commit=False,
            ) as worker_db:
                turn_result = answer_customs_question(
                    worker_db,
                    message=payload.message,
                    conversation_id=payload.conversation_id,
                    shipment_id=payload.shipment_id,
                    on_stage=lambda stage: event_queue.put(("stage", stage)),
                )
            event_queue.put(("result", turn_result))
        except BaseException as exc:  # noqa: BLE001 - forwarded to SSE stream consumer
            event_queue.put(("error", exc))

    worker = threading.Thread(
        target=run_pipeline,
        name="customs-chat-stream",
        daemon=True,
    )
    worker.start()

    emitted_stages: set[str] = set()
    result: ChatTurnResult | None = None
    try:
        while True:
            kind, item = event_queue.get()
            if kind == "stage":
                stage_name = str(item)
                if stage_name not in emitted_stages:
                    emitted_stages.add(stage_name)
                    yield _sse(
                        "stage",
                        {"stage": stage_name, "label": _stage_label(stage_name)},
                    )
            elif kind == "result":
                if isinstance(item, ChatTurnResult):
                    result = item
                break
            elif kind == "error":
                if isinstance(item, Exception):
                    logger.exception("Customs chat stream pipeline failed", exc_info=item)
                    yield _sse(
                        "error",
                        {
                            "detail": (
                                "The assistant ran into an unexpected problem while "
                                "preparing this answer. Please try again."
                            )
                        },
                    )
                    return
                if isinstance(item, BaseException):
                    raise item
                return
    finally:
        # Ensure the worker finishes touching the SQLAlchemy session before
        # FastAPI tears down get_db_session(), even if the client disconnects.
        worker.join()

    if result is None:
        return

    for stage in result.stages:
        if stage not in emitted_stages:
            emitted_stages.add(stage)
            yield _sse("stage", {"stage": stage, "label": _stage_label(stage)})

    yield from _stream_result(result, include_stages=False)


def _stream_result(
    result: ChatTurnResult, *, include_stages: bool = True
) -> Generator[str, None, None]:
    if include_stages:
        for stage in result.stages:
            yield _sse("stage", {"stage": stage, "label": _stage_label(stage)})
    yield _sse(
        "meta",
        {
            "conversation_id": str(result.conversation_id),
            "message_id": str(result.message_id),
            "scope_intent": result.scope_intent,
            "mode": result.mode,
            "evidence_band": result.evidence_band,
            "stages": list(result.stages),
        },
    )
    words = result.answer.split(" ")
    for start in range(0, len(words), _STREAM_CHUNK_WORDS):
        chunk = " ".join(words[start : start + _STREAM_CHUNK_WORDS])
        if start + _STREAM_CHUNK_WORDS < len(words):
            chunk += " "
        yield _sse("token", {"text": chunk})
    yield _sse("sources", {"sources": [s.model_dump() for s in _citations_to_schema(result.citations)]})
    checklist_schema = _checklist_tool_to_schema(result.checklist_tool)
    tariff_schema = _tariff_lookup_to_schema(result.tariff_lookup)
    if checklist_schema is not None or tariff_schema is not None:
        yield _sse(
            "tool_result",
            {
                "checklist_tool": checklist_schema.model_dump() if checklist_schema else None,
                "tariff_lookup": tariff_schema.model_dump() if tariff_schema else None,
            },
        )
    yield _sse(
        "done",
        {
            "mode": result.mode,
            "confidence": result.confidence,
            "follow_ups": list(result.follow_ups),
            "disclaimer": result.disclaimer,
            "latency_ms": result.latency_ms,
        },
    )


@router.post("/messages")
def post_message(payload: ChatMessageRequest, db: Session = Depends(get_db_session)):
    if payload.conversation_id:
        conv = db.get(ChatConversation, payload.conversation_id)
        if conv is not None and payload.shipment_id is not None:
            if conv.shipment_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="General conversation cannot be rebound to a shipment.",
                )
            if conv.shipment_id != payload.shipment_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Conversation is bound to a different shipment.",
                )

    if not payload.stream:
        result = answer_customs_question(
            db,
            message=payload.message,
            conversation_id=payload.conversation_id,
            shipment_id=payload.shipment_id,
        )
        return _to_response(result)

    return StreamingResponse(
        _stream_live_turn(db, payload),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationHistoryResponse)
def get_conversation(conversation_id: UUID, db: Session = Depends(get_db_session)):
    conversation = db.get(ChatConversation, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    role_order = case((ChatTurn.role == "assistant", 1), else_=0)
    turns = (
        db.execute(
            select(ChatTurn)
            .where(ChatTurn.conversation_id == conversation_id)
            .order_by(ChatTurn.created_at.asc(), role_order.asc())
        )
        .scalars()
        .all()
    )
    return ConversationHistoryResponse(
        id=conversation.id,
        shipment_id=conversation.shipment_id,
        turns=[
            ConversationTurnSchema(
                id=turn.id,
                role=turn.role,
                content=turn.content,
                mode=turn.mode,
                evidence_band=turn.evidence_band,
                sources=[SourceSchema(**c) for c in (turn.citations or [])],
            )
            for turn in turns
        ],
    )


@router.get("/suggestions")
def get_suggestions():
    return {"suggestions": list(chat_config.STARTER_SUGGESTIONS)}


@router.post("/feedback", status_code=status.HTTP_204_NO_CONTENT)
def post_feedback(payload: FeedbackRequest, db: Session = Depends(get_db_session)):
    found = record_feedback(db, payload.message_id, payload.rating)
    if not found:
        raise HTTPException(status_code=404, detail="Message not found")


@router.get("/coverage", response_model=CoverageResponse)
def get_coverage(db: Session = Depends(get_db_session)):
    scope = get_knowledge_corpus_scope(db)
    snapshot = get_corpus_snapshot_date(db)
    return CoverageResponse(
        indexed_documents=list(scope.source_documents),
        document_types=list(scope.document_types),
        trade_directions_covered=[
            "export",
            "import (Import Policy Order 2022, Customs Act/Rules, PSW Import Manual, Baggage Rules, Vehicles, DIRBS, and Fifth Schedule)",
        ],
        known_gaps=_KNOWN_GAPS,
        corpus_snapshot_date=snapshot.isoformat() if snapshot else None,
    )
