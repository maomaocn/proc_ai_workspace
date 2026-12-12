"""Read business progress before offering an explicitly confirmed in-app reminder."""

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.errors import AppError
from app.models.approval import AgentEvent, AgentRun, AgentStep, ApprovalTask, AuditEvent
from app.models.chat import ChatMessage, ChatSession
from app.models.identity import User
from app.models.notification import ApprovalReminder
from app.models.procurement import PurchaseRequest
from app.schemas.chat import ChatMessageRead, ChatTurnResponse
from app.schemas.common import Page
from app.services.access import load_access

STATUS_NOTES = {
    "DRAFT": "草稿，尚未提交审批，请先核对采购分析并提交。",
    "SUBMITTED": "已提交，正在进入审批流程。",
    "PENDING_APPROVAL": "审批中，等待当前审批人处理。",
    "APPROVED": "审批已通过，等待采购执行。",
    "REJECTED": "审批已驳回，请查看审批意见。",
    "ORDERED": "已模拟下单，等待收货。",
    "RECEIVED": "已模拟收货，等待关闭。",
    "CLOSED": "采购流程已关闭。",
    "CANCELLED": "申请已撤销。",
    "VOID_PENDING": "作废申请待上级审批，审批期间暂停采购执行。",
    "VOIDED": "作废申请已获批准，采购申请已作废。",
}


def is_progress_query(text: str) -> bool:
    text = re.sub(r"\s+", "", text).lower()
    subject = any(
        word in text for word in ("采购", "申请", "审批", "报批", "单子", "purchase", "approval")
    )
    question = any(
        word in text
        for word in (
            "进度",
            "进展",
            "走到",
            "处理到",
            "状态",
            "到哪",
            "哪一步",
            "哪一环",
            "批了",
            "通过了吗",
            "审批人",
            "谁审批",
            "谁在审批",
            "谁批",
            "催",
            "什么情况",
            "怎么样了",
            "我的申请",
            "申请列表",
            "status",
            "progress",
        )
    )
    request_lookup = any(
        word in text for word in ("申请", "单子", "我的采购", "我提交", "我发起")
    ) and any(
        word in text
        for word in ("查询", "查看", "查一下", "查查", "看看", "列出", "有哪些", "所有", "列表")
    )
    # A policy lookup such as “查询采购审批制度” still belongs to the knowledge/intent path.
    policy_lookup = any(word in text for word in ("制度", "规则", "政策", "规定"))
    return subject and (question or request_lookup) and not policy_lookup


def purchase_summary(purchase):
    return {
        "id": str(purchase.id),
        "title": purchase.title,
        "category": purchase.category,
        "quantity": purchase.quantity,
        "total_budget": str(purchase.total_budget),
        "created_at": purchase.created_at.isoformat(),
    }


async def candidates(db, actor, source=None, page=1, page_size=10):
    filters = [PurchaseRequest.requester_id == actor.id]
    if source is not None:
        filters.append(PurchaseRequest.created_at <= source.created_at)
    total = await db.scalar(select(func.count()).select_from(PurchaseRequest).where(*filters))
    rows = (
        await db.scalars(
            select(PurchaseRequest)
            .where(*filters)
            .order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return Page(
        items=[purchase_summary(row) for row in rows],
        total=total or 0,
        page=page,
        page_size=page_size,
    ).model_dump(mode="json")


async def persist_turn(db, chat_session, actor, user_text, content, progress, node, source=None):
    now = datetime.now(UTC)
    run = AgentRun(
        user_id=actor.id,
        run_type="CHAT",
        status="SUCCEEDED",
        started_at=now,
        finished_at=now,
        model_provider=settings.model_provider,
        step_count=1,
        steps=[],
        events=[],
    )
    db.add(run)
    await db.flush()
    run.steps.append(
        AgentStep(
            step_index=0,
            node_name=node,
            status="SUCCEEDED",
            started_at=now,
            finished_at=now,
            duration_ms=0,
            output_summary=f"phase={progress['phase']}",
        )
    )
    events = [
        ("run.started", {"status": "RUNNING"}),
        ("node.started", {"node": node, "status": "RUNNING"}),
        ("message.delta", {"text_delta": content}),
        ("node.completed", {"node": node, "status": "SUCCEEDED"}),
        ("run.completed", {"status": "SUCCEEDED"}),
    ]
    for seq, (kind, data) in enumerate(events, 1):
        run.events.append(
            AgentEvent(
                seq=seq,
                event_type=kind,
                data_json={
                    "run_id": str(run.id),
                    "seq": seq,
                    "timestamp": now.isoformat(),
                    **data,
                },
            )
        )
    user_message = ChatMessage(
        session_id=chat_session.id,
        sender="USER",
        content=user_text,
        status="COMPLETED",
        run_id=run.id,
    )
    assistant = ChatMessage(
        session_id=chat_session.id,
        sender="ASSISTANT",
        content=content,
        status="COMPLETED",
        run_id=run.id,
        payload_json={"kind": "PROCUREMENT_PROGRESS", "progress": progress},
    )
    db.add_all([user_message, assistant])
    chat_session.updated_at = now
    await db.commit()
    await db.refresh(user_message)
    await db.refresh(assistant)
    return ChatTurnResponse(
        run_id=run.id,
        user_message=ChatMessageRead.model_validate(user_message),
        assistant_message=ChatMessageRead.model_validate(assistant),
        source_message=ChatMessageRead.model_validate(source) if source else None,
    )


async def lookup_turn(db, chat_session, actor, text):
    listing = await candidates(db, actor)
    content = (
        (
            f"找到您提交的 {listing['total']} 条采购申请（包含其他会话和手动创建的申请）。"
            "请选择要查询的申请，确认后我会汇报当前进度。"
        )
        if listing["total"]
        else ("您目前没有采购申请。可以先创建采购申请，再查询进度。")
    )
    return await persist_turn(
        db,
        chat_session,
        actor,
        text,
        content,
        {"phase": "SELECT", "selection": listing},
        "lookup_my_procurements",
    )


async def progress_context(db, actor, message_id, phase):
    # Same lock order as chat history changes and intent confirmation.
    from app.services.chat_history import lock_history

    await lock_history(db, actor.id)
    message = await db.scalar(
        select(ChatMessage)
        .where(ChatMessage.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if message is None:
        raise AppError(404, "NOT_FOUND", "消息不存在")
    chat = await db.scalar(
        select(ChatSession)
        .where(ChatSession.id == message.session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if chat is None or chat.deleted_at is not None:
        raise AppError(404, "NOT_FOUND", "会话不存在")
    if chat.owner_id != actor.id:
        raise AppError(403, "FORBIDDEN", "无权访问此会话")
    if chat.archived_at is not None:
        raise AppError(409, "STATE_CONFLICT", "归档会话不能继续操作")
    payload = message.payload_json or {}
    if (
        message.sender != "ASSISTANT"
        or payload.get("kind") != "PROCUREMENT_PROGRESS"
        or payload.get("progress", {}).get("phase") != phase
    ):
        raise AppError(409, "STATE_CONFLICT", "该消息不支持此操作")
    if phase == "SELECT" and message.status == "CONFIRMED":
        raise AppError(
            409,
            "PROGRESS_SELECTION_CONFIRMED",
            "本次查询已提交，不能重新选择；如需再次查询，请发送新的查询请求。",
        )
    return message, chat


async def report_turn(db, actor, source, chat, identifiers):
    purchases = (
        await db.scalars(
            select(PurchaseRequest)
            .where(
                PurchaseRequest.id.in_(identifiers),
                PurchaseRequest.requester_id == actor.id,
                PurchaseRequest.created_at <= source.created_at,
            )
            .options(
                selectinload(PurchaseRequest.approval_tasks).selectinload(ApprovalTask.assignee)
            )
            .execution_options(populate_existing=True)
            .order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id.desc())
        )
    ).all()
    if len(purchases) != len(identifiers):
        raise AppError(404, "NOT_FOUND", "所选申请不存在或不属于当前账号，请重新查询")
    # The row and owner-history locks held by progress_context serialize confirmations.
    # Persist the consumed selection together with the report; failed queries remain retryable.
    source.status = "CONFIRMED"
    source.payload_json = {
        **source.payload_json,
        "progress": {
            **source.payload_json["progress"],
            "selected_requests": [purchase_summary(purchase) for purchase in purchases],
            "selection_confirmed_at": datetime.now(UTC).isoformat(),
        },
    }
    reports, previews = [], []
    for purchase in purchases:
        tasks = []
        for task in purchase.current_approval_tasks if purchase.status != "DRAFT" else []:
            target = task.assignee
            name = (target.nickname or target.username) if target else "审批人已不可用"
            tasks.append(
                {
                    "id": str(task.id),
                    "stage": task.stage,
                    "status": task.status,
                    "assignee_name": name,
                    "comment": task.decision_comment,
                    "decided_at": task.decided_at.isoformat() if task.decided_at else None,
                    "updated_at": task.updated_at.isoformat(),
                }
            )
            if (
                purchase.status in {"PENDING_APPROVAL", "VOID_PENDING"}
                and task.status == "PENDING"
                and target
                and target.is_active
                and "approval:use" in (await load_access(db, target)).permissions
            ):
                sender = actor.nickname or actor.username
                previews.append(
                    {
                        "task_id": str(task.id),
                        "purchase_request_id": str(purchase.id),
                        "version": purchase.version,
                        "recipient_id": str(target.id),
                        "recipient_name": name,
                        "title": f"采购审批提醒：{purchase.title}",
                        "content": f"{sender} 提醒您处理采购申请「{purchase.title}」"
                        f"（申请编号：{purchase.id}，预算：¥{purchase.total_budget}）。"
                        f"当前待您进行第 {task.stage} 级审批，请前往审批待办查看。",
                    }
                )
        reports.append(
            {
                **purchase_summary(purchase),
                "status": purchase.status,
                "status_note": STATUS_NOTES[purchase.status],
                "version": purchase.version,
                "updated_at": purchase.updated_at.isoformat(),
                "tasks": tasks,
            }
        )
    content = "已查询所选申请的当前进度。"
    content += (
        "如需催审，请核对下方站内信收件人和内容，再选择是否发送。"
        if previews
        else "当前没有可通知的待审批人，无需发送催审站内信。"
    )
    return await persist_turn(
        db,
        chat,
        actor,
        f"确认查询所选 {len(purchases)} 条采购申请的进度",
        content,
        {
            "phase": "REPORT",
            "source_message_id": str(source.id),
            "reports": reports,
            "reminders": previews,
            "queried_at": datetime.now(UTC).isoformat(),
            "reminder_decision": None,
        },
        "read_procurement_progress",
        source=source,
    )


async def decide_reminders(db, actor, message, chat, action, request_id):
    progress = message.payload_json["progress"]
    previous = progress.get("reminder_decision")
    if previous:
        if previous != action:
            raise AppError(409, "STATE_CONFLICT", "已处理本次通知选择，请重新查询进度")
        return ChatMessageRead.model_validate(message)
    previews = progress.get("reminders", [])
    if action == "SEND":
        if not previews:
            raise AppError(409, "STATE_CONFLICT", "没有可通知的待审批人")
        # Match approval/lifecycle lock order: purchase, then task.
        for preview in sorted(previews, key=lambda item: item["purchase_request_id"]):
            purchase = await db.scalar(
                select(PurchaseRequest)
                .where(
                    PurchaseRequest.id == uuid.UUID(preview["purchase_request_id"]),
                    PurchaseRequest.requester_id == actor.id,
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            task = await db.scalar(
                select(ApprovalTask)
                .where(
                    ApprovalTask.id == uuid.UUID(preview["task_id"]),
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            target = await db.scalar(
                select(User).where(User.id == uuid.UUID(preview["recipient_id"]))
            )
            if (
                purchase is None
                or purchase.status not in {"PENDING_APPROVAL", "VOID_PENDING"}
                or purchase.version != preview["version"]
                or task is None
                or task.request_id != purchase.id
                or task.status != "PENDING"
                or str(task.assignee_id) != preview["recipient_id"]
                or target is None
                or not target.is_active
                or "approval:use" not in (await load_access(db, target)).permissions
            ):
                raise AppError(
                    409, "PROGRESS_CHANGED", "审批进度或审批人已变化，请重新发起查询后确认通知"
                )
        for preview in previews:
            db.add(
                ApprovalReminder(
                    source_message_id=message.id,
                    task_id=uuid.UUID(preview["task_id"]),
                    sender_id=actor.id,
                    recipient_id=uuid.UUID(preview["recipient_id"]),
                    title=preview["title"],
                    content=preview["content"],
                )
            )
        db.add(
            AuditEvent(
                actor_id=actor.id,
                action="APPROVAL_REMINDER_SENT",
                resource_type="CHAT_MESSAGE",
                resource_id=message.id,
                after_json={
                    "channel": "IN_APP",
                    "task_ids": [p["task_id"] for p in previews],
                    "recipient_ids": [p["recipient_id"] for p in previews],
                },
                request_id=request_id,
            )
        )
    message.payload_json = {
        **message.payload_json,
        "progress": {
            **progress,
            "reminder_decision": action,
            "decided_at": datetime.now(UTC).isoformat(),
        },
    }
    chat.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(message)
    return ChatMessageRead.model_validate(message)
