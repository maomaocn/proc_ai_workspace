import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DatabaseSession
from app.core.errors import AppError
from app.models.approval import ApprovalTask
from app.models.notification import ApprovalReminder
from app.schemas.common import Page

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def notification_read(row, request_id):
    return dict(
        id=str(row.id),
        task_id=str(row.task_id),
        kind=row.kind,
        request_id=str(request_id),
        title=row.title,
        content=row.content,
        created_at=row.created_at,
        read_at=row.read_at,
    )


@router.get("")
async def list_notifications(
    user: CurrentUser,
    session: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    unread_only: bool = False,
):
    filters = [ApprovalReminder.recipient_id == user.id]
    if unread_only:
        filters.append(ApprovalReminder.read_at.is_(None))
    total = await session.scalar(
        select(func.count())
        .select_from(ApprovalReminder)
        .join(ApprovalTask, ApprovalTask.id == ApprovalReminder.task_id)
        .where(*filters)
    )
    rows = (
        await session.execute(
            select(ApprovalReminder, ApprovalTask.request_id)
            .join(ApprovalTask, ApprovalTask.id == ApprovalReminder.task_id)
            .where(*filters)
            .order_by(ApprovalReminder.created_at.desc(), ApprovalReminder.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return Page(
        items=[notification_read(row, request_id) for row, request_id in rows],
        total=total or 0,
        page=page,
        page_size=page_size,
    )


@router.post("/{notification_id}/read")
async def read_notification(
    notification_id: uuid.UUID, user: CurrentUser, session: DatabaseSession
):
    result = (
        await session.execute(
            select(ApprovalReminder, ApprovalTask.request_id)
            .join(ApprovalTask, ApprovalTask.id == ApprovalReminder.task_id)
            .where(
                ApprovalReminder.id == notification_id,
                ApprovalReminder.recipient_id == user.id,
            )
            .with_for_update(of=ApprovalReminder)
        )
    ).one_or_none()
    if result is None:
        raise AppError(404, "NOT_FOUND", "站内信不存在")
    row, request_id = result
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        await session.commit()
        await session.refresh(row)
    return notification_read(row, request_id)
