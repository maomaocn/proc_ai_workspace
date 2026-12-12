import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.models.identity import User
from app.models.knowledge import KnowledgeACL, KnowledgeChangeRequest, KnowledgeCollection

PERMISSION_RANK = {"READ": 1, "WRITE": 2, "ADMIN": 3}


async def collection_permission(
    session: AsyncSession,
    user: User,
    collection_id: uuid.UUID,
) -> tuple[KnowledgeCollection, str]:
    collection = await get_live(session, KnowledgeCollection, collection_id)
    if collection is None or collection.is_delete or collection.deleted_at:
        raise AppError(404, "NOT_FOUND", "知识库不存在")
    if "ADMIN" in user.roles:
        return collection, "ADMIN"
    if collection.created_by == user.id:
        return collection, "ADMIN"
    if "APPROVER" in user.roles and await session.scalar(
        select(KnowledgeChangeRequest.id).where(
            KnowledgeChangeRequest.collection_id == collection_id,
            KnowledgeChangeRequest.approver_id == user.id,
            KnowledgeChangeRequest.status == "PENDING",
        )
    ):
        return collection, "READ"

    conditions = [
        (KnowledgeACL.principal_type == "USER") & (KnowledgeACL.principal_id == str(user.id))
    ]
    if user.roles:
        conditions.append(
            (KnowledgeACL.principal_type == "ROLE")
            & (KnowledgeACL.principal_id.in_(sorted(user.roles)))
        )
    permissions = list(
        (
            await session.scalars(
                select(KnowledgeACL.permission).where(
                    KnowledgeACL.collection_id == collection_id,
                    or_(*conditions),
                )
            )
        ).all()
    )
    if collection.visibility == "PUBLIC" and collection.publication_status == "APPROVED":
        permissions.append("READ")
    if not permissions:
        raise AppError(403, "FORBIDDEN", "无权访问此知识库")
    effective = max(permissions, key=PERMISSION_RANK.__getitem__)
    return collection, effective


async def require_collection_permission(
    session: AsyncSession,
    user: User,
    collection_id: uuid.UUID,
    minimum: str,
) -> tuple[KnowledgeCollection, str]:
    collection, permission = await collection_permission(session, user, collection_id)
    if PERMISSION_RANK[permission] < PERMISSION_RANK[minimum]:
        raise AppError(403, "FORBIDDEN", "无权执行此知识库操作")
    if minimum in {"WRITE", "ADMIN"}:
        collection = await session.scalar(
            select(KnowledgeCollection)
            .where(KnowledgeCollection.id == collection_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if collection is None or collection.is_delete or collection.deleted_at:
            raise AppError(404, "NOT_FOUND", "知识库不存在")
        if await session.scalar(
            select(KnowledgeChangeRequest.id).where(
                KnowledgeChangeRequest.collection_id == collection_id,
                KnowledgeChangeRequest.status == "PENDING",
            )
        ):
            raise AppError(409, "KNOWLEDGE_CHANGE_PENDING", "撤回或删除申请审批中，暂不能修改资料")
        if collection.publication_status == "PENDING" or collection.visibility == "PUBLIC":
            raise AppError(
                409,
                "KNOWLEDGE_READ_ONLY",
                "审核中或已公开的知识库不能修改，请先撤回公开申请或公开状态",
            )
    return collection, permission


def accessible_collection_query(user: User):
    query = select(KnowledgeCollection).where(KnowledgeCollection.deleted_at.is_(None))
    if "ADMIN" in user.roles:
        return query.order_by(KnowledgeCollection.name)
    role_condition = (
        (KnowledgeACL.principal_type == "ROLE")
        & (KnowledgeACL.principal_id.in_(sorted(user.roles)))
        if user.roles
        else False
    )
    return (
        query.outerjoin(KnowledgeACL)
        .where(
            or_(
                KnowledgeCollection.created_by == user.id,
                (KnowledgeCollection.visibility == "PUBLIC")
                & (KnowledgeCollection.publication_status == "APPROVED"),
                (KnowledgeACL.principal_type == "USER")
                & (KnowledgeACL.principal_id == str(user.id)),
                role_condition,
                select(KnowledgeChangeRequest.id)
                .where(
                    KnowledgeChangeRequest.collection_id == KnowledgeCollection.id,
                    KnowledgeChangeRequest.approver_id == user.id,
                    KnowledgeChangeRequest.status == "PENDING",
                )
                .correlate(KnowledgeCollection)
                .exists()
                if "APPROVER" in user.roles
                else False,
            )
        )
        .distinct()
        .order_by(KnowledgeCollection.name)
    )
