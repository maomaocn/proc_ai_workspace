import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import String, case, cast, func, select

from app.analysis.service import start_analysis
from app.api.deps import CurrentUser, DatabaseSession
from app.core.config import settings
from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.knowledge.scope import selected_search, validate_scope
from app.llm import LLMProvider, ModelProviderError, get_llm_provider
from app.llm.intents import FIELD_LABELS, REQUIRED_INTENT_FIELDS
from app.models.approval import AgentEvent, AgentRun, AgentStep
from app.models.chat import ChatMessage, ChatSession
from app.models.procurement import PurchaseRequest
from app.schemas.chat import (
    ChatMessageCreate,
    ChatMessageRead,
    ChatProcurementRead,
    ChatSessionCreate,
    ChatSessionDeleteResult,
    ChatSessionMove,
    ChatSessionRead,
    ChatSessionSelection,
    ChatSessionUpdate,
    ChatTurnResponse,
    IntentConfirmationRequest,
    IntentConfirmationResponse,
    IntentParseRequest,
    IntentParseResponse,
    ProgressSelection,
    ReminderDecision,
)
from app.schemas.common import Page
from app.services import chat_progress
from app.services.chat_history import delete_history, lock_history, move_history
from app.services.procurement import procurement_service

router = APIRouter(prefix="/chat", tags=["Chat"])
LLMDependency = Annotated[LLMProvider, Depends(get_llm_provider)]


async def owned_session(
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    session: DatabaseSession,
    *,
    for_update: bool = False,
) -> ChatSession:
    chat_session = (
        await session.scalar(
            select(ChatSession)
            .where(ChatSession.id == session_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if for_update
        else await get_live(session, ChatSession, session_id)
    )
    if chat_session is None or chat_session.deleted_at is not None:
        raise AppError(404, "NOT_FOUND", "会话不存在")
    if chat_session.owner_id != user_id:
        raise AppError(403, "FORBIDDEN", "无权访问此会话")
    return chat_session


@router.get("/sessions", response_model=Page[ChatSessionRead])
async def list_sessions(
    user: CurrentUser,
    session: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    include_archived: bool = False,
) -> Page[ChatSessionRead]:
    filters = [ChatSession.owner_id == user.id, ChatSession.deleted_at.is_(None)]
    if not include_archived:
        filters.append(ChatSession.archived_at.is_(None))
    total = await session.scalar(select(func.count()).select_from(ChatSession).where(*filters)) or 0
    query = (
        select(ChatSession)
        .where(*filters)
        .order_by(ChatSession.sort_position, ChatSession.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list((await session.scalars(query)).all())
    return Page(items=items, page=page, page_size=page_size, total=total)


@router.post("/sessions", response_model=ChatSessionRead, status_code=201)
async def create_session(
    body: ChatSessionCreate, user: CurrentUser, session: DatabaseSession
) -> ChatSession:
    ids = await validate_scope(
        session, user, body.knowledge_category_id, body.knowledge_collection_ids
    )
    await lock_history(session, user.id)
    first_position = await session.scalar(
        select(func.min(ChatSession.sort_position)).where(
            ChatSession.owner_id == user.id,
            ChatSession.deleted_at.is_(None),
            ChatSession.archived_at.is_(None),
        )
    )
    chat_session = ChatSession(
        owner_id=user.id,
        title=body.title.strip(),
        knowledge_category_id=body.knowledge_category_id,
        knowledge_collection_ids=ids,
        sort_position=(first_position - 1) if first_position is not None else 0,
    )
    session.add(chat_session)
    await session.commit()
    await session.refresh(chat_session)
    return chat_session


@router.post("/sessions/reorder", response_model=list[ChatSessionRead])
async def reorder_sessions(body: ChatSessionMove, user: CurrentUser, session: DatabaseSession):
    return await move_history(session, user.id, body)


@router.post("/sessions/batch-delete", response_model=ChatSessionDeleteResult)
async def batch_delete_sessions(
    body: ChatSessionSelection, request: Request, user: CurrentUser, session: DatabaseSession
):
    identifiers = await delete_history(session, user.id, body.session_ids, request.state.request_id)
    return ChatSessionDeleteResult(deleted_ids=identifiers)


@router.delete("/sessions/{session_id}", status_code=204)
async def delete_session(
    session_id: uuid.UUID, request: Request, user: CurrentUser, session: DatabaseSession
):
    await delete_history(session, user.id, [session_id], request.state.request_id)


@router.get("/sessions/{session_id}", response_model=ChatSessionRead)
async def get_session_details(
    session_id: uuid.UUID, user: CurrentUser, session: DatabaseSession
) -> ChatSession:
    return await owned_session(session_id, user.id, session)


@router.patch("/sessions/{session_id}", response_model=ChatSessionRead)
async def update_session(
    session_id: uuid.UUID,
    body: ChatSessionUpdate,
    user: CurrentUser,
    session: DatabaseSession,
) -> ChatSession:
    await lock_history(session, user.id)
    chat_session = await owned_session(session_id, user.id, session, for_update=True)
    if {"knowledge_category_id", "knowledge_collection_ids"}.intersection(body.model_fields_set):
        category = (
            body.knowledge_category_id
            if "knowledge_category_id" in body.model_fields_set
            else chat_session.knowledge_category_id
        )
        ids = (
            body.knowledge_collection_ids
            if "knowledge_collection_ids" in body.model_fields_set
            else []
        )
        chat_session.knowledge_collection_ids = await validate_scope(session, user, category, ids)
        chat_session.knowledge_category_id = category
    if body.title is not None:
        chat_session.title = body.title.strip()
    if body.archived is not None:
        chat_session.archived_at = datetime.now(UTC) if body.archived else None
    await session.commit()
    await session.refresh(chat_session)
    return chat_session


@router.get("/sessions/{session_id}/messages", response_model=Page[ChatMessageRead])
async def list_messages(
    session_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Page[ChatMessageRead]:
    await owned_session(session_id, user.id, session)
    total = (
        await session.scalar(
            select(func.count())
            .select_from(ChatMessage)
            .where(ChatMessage.session_id == session_id)
        )
        or 0
    )
    query = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(
            ChatMessage.created_at.asc(),
            case((ChatMessage.sender == "USER", 0), else_=1),
            ChatMessage.id.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list((await session.scalars(query)).all())
    return Page(items=items, page=page, page_size=page_size, total=total)


@router.get("/sessions/{session_id}/procurements", response_model=list[ChatProcurementRead])
async def session_procurements(
    session_id: uuid.UUID, user: CurrentUser, session: DatabaseSession
) -> list[ChatProcurementRead]:
    await owned_session(session_id, user.id, session)
    # Read only the current business rows linked to this user's confirmed messages. Never infer
    # business status from message.status, or rewrite historical messages when approval advances.
    rows = (
        (
            await session.execute(
                select(
                    PurchaseRequest.id,
                    PurchaseRequest.status,
                    PurchaseRequest.version,
                    PurchaseRequest.updated_at,
                )
                .join(
                    ChatMessage,
                    cast(PurchaseRequest.id, String)
                    == ChatMessage.payload_json["purchase_request_id"].as_string(),
                )
                .where(
                    ChatMessage.session_id == session_id,
                    ChatMessage.sender == "ASSISTANT",
                    ChatMessage.status == "CONFIRMED",
                    PurchaseRequest.requester_id == user.id,
                )
                .distinct()
                .order_by(PurchaseRequest.id)
            )
        )
        .mappings()
        .all()
    )
    return [ChatProcurementRead.model_validate(row) for row in rows]


@router.post("/parse-intent", response_model=IntentParseResponse)
async def parse_intent(
    body: IntentParseRequest,
    user: CurrentUser,
    session: DatabaseSession,
    provider: LLMDependency,
) -> IntentParseResponse:
    if body.session_id is not None:
        await owned_session(body.session_id, user.id, session)
    try:
        return await provider.extract_purchase_intent(body.text)
    except ModelProviderError as exc:
        raise AppError(503, "MODEL_UNAVAILABLE", "模型暂时无法解析采购需求") from exc


@router.post("/sessions/{session_id}/messages", response_model=ChatTurnResponse)
async def send_message(
    session_id: uuid.UUID,
    body: ChatMessageCreate,
    user: CurrentUser,
    session: DatabaseSession,
    provider: LLMDependency,
) -> ChatTurnResponse:
    chat_session = await owned_session(session_id, user.id, session)
    if chat_session.archived_at is not None:
        raise AppError(409, "STATE_CONFLICT", "归档会话不能继续发送消息")
    if chat_progress.is_progress_query(body.content):
        chat_session = await owned_session(session_id, user.id, session, for_update=True)
        if chat_session.archived_at is not None:
            raise AppError(409, "STATE_CONFLICT", "归档会话不能继续发送消息")
        return await chat_progress.lookup_turn(session, chat_session, user, body.content)
    selected_ids = await validate_scope(
        session, user, chat_session.knowledge_category_id, chat_session.knowledge_collection_ids
    )
    # Current-turn text is sent to the provider for structured extraction. Persisted chat history
    # is conversation memory for display/audit, but is intentionally not injected into this call.
    try:
        result = await provider.extract_purchase_intent(body.content)
    except ModelProviderError as exc:
        raise AppError(503, "MODEL_UNAVAILABLE", "模型暂时无法解析采购需求") from exc

    knowledge_result = await selected_search(session, user, selected_ids, body.content)
    # The model call may outlive a deletion or archive request from another browser tab.
    chat_session = await owned_session(session_id, user.id, session, for_update=True)
    if chat_session.archived_at is not None:
        raise AppError(409, "STATE_CONFLICT", "归档会话不能继续发送消息")

    started_at = datetime.now(UTC)
    # CHAT runs use the same run/step/event observability model as workflows and the Harness.
    # This unifies tracing; it does not mean this endpoint executes the LangGraph approval graph.
    run = AgentRun(
        user_id=user.id,
        request_id=None,
        graph_thread_id=None,
        run_type="CHAT",
        status="RUNNING",
        started_at=started_at,
        model_provider=settings.model_provider,
        max_steps=settings.agent_max_steps,
        total_timeout_ms=round(settings.agent_total_timeout_seconds * 1000),
        step_count=1,
        tool_call_count=0,
        retry_count=0,
        steps=[],
        events=[],
    )
    session.add(run)
    await session.flush()
    run_id = run.id
    user_message = ChatMessage(
        session_id=session_id,
        sender="USER",
        content=body.content,
        status="COMPLETED",
        run_id=run_id,
    )
    assistant_content = result.follow_up_question or (
        f"已整理 {result.intent.quantity} 项 {result.intent.category} 采购需求，请核对并确认。"
    )
    if knowledge_result.has_sufficient_evidence:
        assistant_content = f"{knowledge_result.answer}\n\n{assistant_content}"
    assistant_message = ChatMessage(
        session_id=session_id,
        sender="ASSISTANT",
        content=assistant_content,
        status="COMPLETED",
        run_id=run_id,
        payload_json={
            **result.model_dump(mode="json"),
            "knowledge_result": knowledge_result.model_dump(mode="json"),
            "knowledge_scope": {
                "category_id": str(chat_session.knowledge_category_id)
                if chat_session.knowledge_category_id
                else None,
                "collection_ids": selected_ids,
            },
        },
    )
    finished_at = datetime.now(UTC)
    duration_ms = max(0, round((finished_at - started_at).total_seconds() * 1000))
    run.status = "SUCCEEDED"
    run.finished_at = finished_at
    run.steps.append(
        AgentStep(
            step_index=0,
            node_name="parse_intent",
            status="SUCCEEDED",
            duration_ms=duration_ms,
            started_at=started_at,
            finished_at=finished_at,
            input_summary="authenticated purchase request text",
            output_summary=f"missing_fields={len(result.missing_fields)}",
        )
    )
    event_payloads = [
        ("run.started", {"status": "RUNNING"}),
        ("node.started", {"node": "parse_intent", "status": "RUNNING"}),
        ("message.delta", {"text_delta": assistant_content}),
        ("node.completed", {"node": "parse_intent", "status": "SUCCEEDED"}),
        ("run.completed", {"status": "SUCCEEDED"}),
    ]
    # Persist before serving SSE so reconnects remain read-only and cannot duplicate chat writes.
    for seq, (event_type, payload) in enumerate(event_payloads, start=1):
        run.events.append(
            AgentEvent(
                seq=seq,
                event_type=event_type,
                data_json={
                    "run_id": str(run.id),
                    "seq": seq,
                    "timestamp": finished_at.isoformat(),
                    **payload,
                },
            )
        )
    chat_session.updated_at = datetime.now(UTC)
    session.add_all([user_message, assistant_message])
    await session.commit()
    await session.refresh(user_message)
    await session.refresh(assistant_message)
    return ChatTurnResponse(
        run_id=run_id,
        user_message=ChatMessageRead.model_validate(user_message),
        assistant_message=ChatMessageRead.model_validate(assistant_message),
        parse_result=result,
        knowledge_result=knowledge_result,
    )


@router.post("/messages/{message_id}/confirm-intent", response_model=IntentConfirmationResponse)
async def confirm_intent(
    message_id: uuid.UUID,
    body: IntentConfirmationRequest,
    user: CurrentUser,
    session: DatabaseSession,
) -> IntentConfirmationResponse:
    await lock_history(session, user.id)
    message = await session.scalar(
        select(ChatMessage).where(ChatMessage.id == message_id).with_for_update()
    )
    if message is None:
        raise AppError(404, "NOT_FOUND", "消息不存在")
    chat_session = await owned_session(message.session_id, user.id, session, for_update=True)
    if (
        message.sender != "ASSISTANT"
        or message.payload_json is None
        or "intent" not in message.payload_json
    ):
        raise AppError(409, "STATE_CONFLICT", "该消息不包含可确认的采购意图")

    existing_id = message.payload_json.get("purchase_request_id")
    if existing_id:
        existing_intent = {**(message.payload_json.get("confirmed_intent") or {})}
        existing_intent.setdefault("max_delivery_workdays", None)
        submitted_intent = body.intent.model_dump(mode="json")
        if existing_intent != submitted_intent:
            raise AppError(409, "STATE_CONFLICT", "该采购意图已按其他内容确认")
        purchase = await get_live(session, PurchaseRequest, uuid.UUID(existing_id))
        if purchase is None or purchase.requester_id != user.id:
            raise AppError(409, "STATE_CONFLICT", "已确认采购草稿状态异常")
        return IntentConfirmationResponse(
            message=ChatMessageRead.model_validate(message),
            confirmed_intent=body.intent,
            purchase_request_created=False,
            purchase_request_id=purchase.id,
        )

    missing = [field for field in REQUIRED_INTENT_FIELDS if getattr(body.intent, field) is None]
    if missing:
        labels = [FIELD_LABELS[field] for field in missing]
        raise AppError(
            422,
            "BUSINESS_RULE_VIOLATION",
            "采购意图仍有必填信息未补充",
            {"missing_fields": missing, "missing_labels": labels},
        )

    # Human confirmation is the trust boundary between model-derived data and a business write.
    # ProcurementService/Pydantic recompute deterministic values such as total_budget.
    purchase = procurement_service.from_confirmed_intent(user, body.intent, message.run_id)
    scope = message.payload_json.get("knowledge_scope") or {
        "collection_ids": chat_session.knowledge_collection_ids
    }
    purchase.knowledge_collection_ids = await validate_scope(
        session, user, None, scope["collection_ids"]
    )
    session.add(purchase)
    await session.flush()
    message.status = "CONFIRMED"
    message.payload_json = {
        **message.payload_json,
        "confirmed_intent": body.intent.model_dump(mode="json"),
        "confirmed_at": datetime.now(UTC).isoformat(),
        "purchase_request_id": str(purchase.id),
    }
    chat_session.updated_at = datetime.now(UTC)
    await start_analysis(session, purchase, user, purchase.version)
    await session.refresh(message)
    return IntentConfirmationResponse(
        message=ChatMessageRead.model_validate(message),
        confirmed_intent=body.intent,
        purchase_request_created=True,
        purchase_request_id=purchase.id,
    )


@router.get("/messages/{message_id}/progress-candidates")
async def progress_candidates(
    message_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
):
    message, _ = await chat_progress.progress_context(session, user, message_id, "SELECT")
    return await chat_progress.candidates(session, user, message, page, page_size)


@router.post("/messages/{message_id}/confirm-progress", response_model=ChatTurnResponse)
async def confirm_progress(
    message_id: uuid.UUID,
    body: ProgressSelection,
    user: CurrentUser,
    session: DatabaseSession,
):
    message, chat = await chat_progress.progress_context(session, user, message_id, "SELECT")
    return await chat_progress.report_turn(session, user, message, chat, body.purchase_request_ids)


@router.post("/messages/{message_id}/reminder-decision", response_model=ChatMessageRead)
async def reminder_decision(
    message_id: uuid.UUID,
    body: ReminderDecision,
    request: Request,
    user: CurrentUser,
    session: DatabaseSession,
):
    message, chat = await chat_progress.progress_context(session, user, message_id, "REPORT")
    return await chat_progress.decide_reminders(
        session,
        user,
        message,
        chat,
        body.action,
        request.state.request_id,
    )
