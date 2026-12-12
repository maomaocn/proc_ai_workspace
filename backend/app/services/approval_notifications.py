"""Deliver approval workflow notifications in the same transaction as the state changes."""

import uuid
from collections.abc import Sequence

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import ApprovalDecision, ApprovalTask
from app.models.identity import User
from app.models.notification import ApprovalReminder
from app.models.procurement import PurchaseRequest


def _person_label(user: User) -> str:
    return (
        f"{user.nickname}（{user.username}）"
        if user.nickname and user.nickname != user.username
        else user.username
    )


async def enqueue_approval_pending(
    session: AsyncSession,
    purchase: PurchaseRequest,
    task: ApprovalTask,
    actor: User,
    previous_task: ApprovalTask | None = None,
) -> None:
    request_label = f"「{purchase.title}」（申请编号：{purchase.id}）"
    sender = _person_label(actor)
    title = f"采购申请待您审批 · 第 {task.stage} 级"
    if task.kind == "VOID":
        title = "采购作废申请待您审批"
        content = f"{sender}发起了采购申请{request_label}的作废审批，请查看并处理。"
    elif previous_task is None:
        content = f"{sender}已提交采购申请{request_label}，请处理第 {task.stage} 级审批。"
    else:
        content = (
            f"{_person_label(purchase.requester)}的采购申请{request_label}"
            f"第 {previous_task.stage} 级审批已由 {sender} 通过，请处理第 {task.stage} 级审批。"
        )
    await session.execute(
        insert(ApprovalReminder)
        .values(
            kind="APPROVAL_PENDING",
            task_id=task.id,
            sender_id=actor.id,
            recipient_id=task.assignee_id,
            title=title,
            content=content,
        )
        .on_conflict_do_nothing()
    )


async def enqueue_procurement_handoff(
    session: AsyncSession,
    purchase: PurchaseRequest,
    task: ApprovalTask,
    actor: User,
    recipients: Sequence[uuid.UUID],
) -> None:
    if not recipients:
        return
    content = (
        f"{_person_label(purchase.requester)}的采购申请「{purchase.title}」（申请编号：{purchase.id}）"
        f"已由 {_person_label(actor)} 完成终审并通过，请查看申请和随附报告，跟进后续采购。"
    )
    await session.execute(
        insert(ApprovalReminder)
        .values(
            [
                {
                    "kind": "PROCUREMENT_HANDOFF",
                    "task_id": task.id,
                    "sender_id": actor.id,
                    "recipient_id": recipient_id,
                    "title": "采购申请已通过，请跟进采购",
                    "content": content,
                }
                for recipient_id in recipients
            ]
        )
        .on_conflict_do_nothing()
    )


async def enqueue_approval_result(
    session: AsyncSession,
    purchase: PurchaseRequest,
    task: ApprovalTask,
    decision: ApprovalDecision,
    actor: User,
    next_task: ApprovalTask | None,
):
    if task.kind == "VOID":
        title = "采购申请已作废" if decision.action == "APPROVE" else "采购作废申请未通过"
        outcome = (
            "作废申请已获上级批准，采购申请已标记为已作废。"
            if decision.action == "APPROVE"
            else "上级未同意作废，采购申请仍为已批准状态。"
        )
    elif decision.action == "REJECT":
        title = "采购申请已驳回"
        outcome = "本次申请已驳回，后续审批已结束，请查看审批意见。"
    elif next_task is not None:
        title = f"采购申请第 {task.stage} 级审批已通过"
        outcome = (
            f"本级审批已通过，申请仍需第 {next_task.stage} 级审批"
            f"（{next_task.assignee.username}）处理，尚未全部通过。"
        )
    else:
        title = "采购申请审批已全部通过"
        outcome = "本申请已全部审批通过，等待采购执行。"
    action = "通过" if decision.action == "APPROVE" else "驳回"
    approver = _person_label(actor)
    content = (
        f"您的采购申请「{purchase.title}」第 {task.stage} 级审批已由 {approver} {action}"
        f"（申请编号：{purchase.id}）。{outcome}"
    )
    if task.kind == "VOID":
        content = (
            f"您的采购申请「{purchase.title}」（申请编号：{purchase.id}）"
            f"作废审批已由 {approver} 处理。{outcome}"
        )
    if decision.comment:
        content += f"审批意见：{decision.comment}。"
    # No separate commit: failed approval transactions cannot leave a success notification behind.
    result = await session.execute(
        insert(ApprovalReminder)
        .values(
            kind="APPROVAL_RESULT",
            decision_id=decision.id,
            task_id=task.id,
            sender_id=actor.id,
            recipient_id=purchase.requester_id,
            title=title,
            content=content,
        )
        .on_conflict_do_nothing(index_elements=["decision_id"])
        .returning(ApprovalReminder.id)
    )
    return result.scalar_one_or_none()
