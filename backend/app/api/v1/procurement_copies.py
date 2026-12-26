import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.analysis.service import require_report_acl
from app.api.deps import DatabaseSession, require_permission
from app.core.errors import AppError
from app.models.approval import AuditEvent
from app.models.identity import User
from app.models.procurement import ProcurementCopy, PurchaseRequest
from app.schemas.common import Page

router = APIRouter(prefix="/procurement-copies", tags=["Procurement Copies"])
CopyReader = Annotated[User, Depends(require_permission("procurement:copy:view"))]


@router.get("")
async def list_copies(
    actor: CopyReader,
    db: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
    unread_only: bool = False,
):
    filters = [ProcurementCopy.recipient_id == actor.id, PurchaseRequest.is_delete.is_(False)]
    if unread_only:
        filters.append(ProcurementCopy.read_at.is_(None))
    total = await db.scalar(
        select(func.count()).select_from(ProcurementCopy).join(PurchaseRequest).where(*filters)
    )
    rows = (
        await db.scalars(
            select(ProcurementCopy)
            .join(PurchaseRequest)
            .where(*filters)
            .options(selectinload(ProcurementCopy.request).selectinload(PurchaseRequest.requester))
            .order_by(ProcurementCopy.created_at.desc(), ProcurementCopy.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return Page(
        items=[
            dict(
                id=str(row.id),
                request_id=str(row.request_id),
                title=row.request.title,
                requester=row.request.requester.username,
                requester_name=row.request.requester.nickname or row.request.requester.username,
                total_budget=str(row.request.total_budget),
                status=row.request.status,
                created_at=row.created_at,
                read_at=row.read_at,
            )
            for row in rows
        ],
        total=total or 0,
        page=page,
        page_size=page_size,
    )


@router.post("/{copy_id}/read")
async def read_copy(copy_id: uuid.UUID, actor: CopyReader, db: DatabaseSession, request: Request):
    row = await db.scalar(
        select(ProcurementCopy)
        .where(ProcurementCopy.id == copy_id, ProcurementCopy.recipient_id == actor.id)
        .options(selectinload(ProcurementCopy.request))
        .with_for_update()
    )
    if row is None or row.request is None:
        raise AppError(404, "NOT_FOUND", "抄送记录不存在")
    await require_report_acl(db, actor, row.request.submitted_report)
    if row.read_at is None:
        row.read_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                actor_id=actor.id,
                action="PROCUREMENT_COPY_READ",
                resource_type="PURCHASE_REQUEST",
                resource_id=row.request_id,
                after_json={"copy_id": str(row.id)},
                request_id=request.state.request_id,
            )
        )
        await db.commit()
    return dict(id=str(row.id), request_id=str(row.request_id), read_at=row.read_at)
