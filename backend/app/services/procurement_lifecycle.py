"""Owner-only lifecycle operations with atomic batch validation and retained audit history."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.service import require_analysis_idle
from app.core.errors import AppError
from app.db.soft_delete import soft_delete
from app.models.approval import AuditEvent
from app.models.procurement import PurchaseCandidate
from app.services.procurement import procurement_service

DELETABLE = {"DRAFT", "CLOSED", "CANCELLED", "REJECTED", "VOIDED"}


def require_owner_version(purchase, actor, version):
    if purchase.requester_id != actor.id:
        raise AppError(403, "FORBIDDEN", "只有申请人可以操作自己的采购申请")
    if purchase.version != version:
        raise AppError(409, "STATE_CONFLICT", "采购申请状态或版本已变化，请刷新后重试")


def audit(session, purchase, actor, request_id, action, before):
    session.add(
        AuditEvent(
            actor_id=actor.id,
            action=action,
            resource_type="PURCHASE_REQUEST",
            resource_id=purchase.id,
            before_json=before,
            after_json={
                "status": purchase.status,
                "version": purchase.version,
                "is_delete": purchase.is_delete,
            },
            request_id=request_id,
        )
    )


async def delete_requests(session: AsyncSession, actor, items, request_id):
    purchases = []
    for item in sorted(items, key=lambda item: str(item.id)):
        purchase = await procurement_service.get(session, item.id, for_update=True)
        require_owner_version(purchase, actor, item.version)
        if purchase.status not in DELETABLE:
            raise AppError(
                409,
                "STATE_CONFLICT",
                "仅可删除草稿、已关闭、已取消、已驳回、已作废的采购申请；整批操作未执行",
            )
        await require_analysis_idle(session, purchase.id)
        purchases.append(purchase)
    for purchase in purchases:
        before = {"status": purchase.status, "version": purchase.version, "is_delete": False}
        purchase.is_delete = True
        purchase.version += 1
        audit(session, purchase, actor, request_id, "PROCUREMENT_DELETED", before)
    await session.commit()
    return {"deleted_ids": [str(item.id) for item in items]}


async def reopen_request(session, actor, identifier, version, request_id):
    purchase = await procurement_service.get(session, identifier, for_update=True)
    require_owner_version(purchase, actor, version)
    if purchase.status not in {"CANCELLED", "REJECTED"}:
        raise AppError(
            409, "STATE_CONFLICT", "只有已取消、已驳回的申请可转回草稿；已批准申请须先申请作废"
        )
    await require_analysis_idle(session, purchase.id)
    from app.services.approval import approval_service

    approval_service.freeze_submission(purchase)
    before = {"status": purchase.status, "version": purchase.version}
    purchase.status = "DRAFT"
    purchase.version += 1
    purchase.submitted_report = None
    await session.execute(
        soft_delete(PurchaseCandidate).where(PurchaseCandidate.request_id == purchase.id)
    )
    audit(session, purchase, actor, request_id, "PROCUREMENT_REOPENED", before)
    await session.commit()
    return procurement_service.to_detail(await procurement_service.get(session, purchase.id))
