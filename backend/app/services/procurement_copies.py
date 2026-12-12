"""Internal procurement receipts; never an external email or a third approval stage."""

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.approval import AuditEvent
from app.models.identity import Department, User
from app.models.procurement import ProcurementCopy
from app.services.access import load_access


async def dispatch_copies(session, purchase, actor, request_id):
    recipients = (
        await session.scalars(
            select(User)
            .join(Department)
            .where(Department.name == "采购部", User.is_active.is_(True), User.deleted_at.is_(None))
            .options(selectinload(User.department))
        )
    ).all()
    existing = set(
        (
            await session.scalars(
                select(ProcurementCopy.recipient_id).where(
                    ProcurementCopy.request_id == purchase.id
                )
            )
        ).all()
    )
    delivered = []
    for user in recipients:
        await load_access(session, user)
        if "procurement:copy:view" in user.permissions and user.id not in existing:
            session.add(ProcurementCopy(request_id=purchase.id, recipient_id=user.id))
            delivered.append(user.id)
    if delivered:
        session.add(
            AuditEvent(
                actor_id=actor.id,
                action="PROCUREMENT_COPIED",
                resource_type="PURCHASE_REQUEST",
                resource_id=purchase.id,
                after_json={
                    "recipient_ids": [str(recipient_id) for recipient_id in delivered],
                    "channel": "IN_APP",
                    "trigger": "FINAL_APPROVAL",
                },
                request_id=request_id,
            )
        )
    return delivered
