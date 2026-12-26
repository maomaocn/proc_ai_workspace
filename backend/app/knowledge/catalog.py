import hashlib
import json
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.db.soft_delete import get_history, get_live
from app.models.identity import User
from app.models.knowledge import (
    DEFAULT_CATEGORY_ID,
    KnowledgeACL,
    KnowledgeCategory,
    KnowledgeChangeRequest,
    KnowledgeCollection,
    KnowledgeDocument,
    KnowledgePublication,
)
from app.rag.permissions import accessible_collection_query
from app.schemas.knowledge import CollectionRead, PublicationRead


async def visible_categories(session, user):
    rows = list(
        (
            await session.scalars(
                select(KnowledgeCategory).order_by(
                    KnowledgeCategory.created_at, KnowledgeCategory.name
                )
            )
        ).all()
    )
    if "ADMIN" in user.roles:
        return rows
    allowed = {row.id for row in rows if row.is_system or row.created_by == user.id}
    collections = (await session.scalars(accessible_collection_query(user))).all()
    by_id = {row.id: row for row in rows}
    for collection in collections:
        current = by_id.get(collection.category_id)
        while current:
            allowed.add(current.id)
            current = by_id.get(current.parent_id)
    return [row for row in rows if row.id in allowed]


def require_category_manager(user):
    if "knowledge:category:manage" not in user.permissions:
        raise AppError(403, "FORBIDDEN", "仅管理员、超级管理员或指定人员可以维护公共分类")


async def require_category(session, user, identifier):
    rows = await visible_categories(session, user)
    found = next((row for row in rows if row.id == identifier), None)
    if not found:
        raise AppError(403, "CATEGORY_UNAVAILABLE", "分类不存在或无权使用")
    return found


async def category_path(session, identifier):
    parts = []
    seen = set()
    while identifier and identifier not in seen:
        seen.add(identifier)
        row = await get_live(session, KnowledgeCategory, identifier)
        if not row:
            break
        parts.insert(0, row.name)
        identifier = row.parent_id
    return parts


async def category_descendants(session, identifier):
    rows = (await session.scalars(select(KnowledgeCategory))).all()
    result = {identifier}
    while True:
        children = {row.id for row in rows if row.parent_id in result}
        if children.issubset(result):
            return result
        result.update(children)


async def collection_read(session, collection, permission):
    count = (
        await session.scalar(
            select(func.count())
            .select_from(KnowledgeDocument)
            .where(
                KnowledgeDocument.collection_id == collection.id,
                KnowledgeDocument.status != "DELETED",
            )
        )
        or 0
    )
    creator = await get_history(session, User, collection.created_by)
    last = await session.scalar(
        select(KnowledgePublication)
        .where(KnowledgePublication.collection_id == collection.id)
        .order_by(KnowledgePublication.created_at.desc())
        .limit(1)
    )
    pending = await session.scalar(
        select(KnowledgeChangeRequest).where(
            KnowledgeChangeRequest.collection_id == collection.id,
            KnowledgeChangeRequest.status == "PENDING",
        )
    )
    return CollectionRead(
        id=collection.id,
        name=collection.name,
        description=collection.description,
        created_by=collection.created_by,
        creator_name=creator.username,
        category_id=collection.category_id,
        category_path=await category_path(session, collection.category_id),
        publication_status=collection.publication_status,
        latest_publication_id=last.id if last else None,
        ever_public=collection.ever_public,
        is_shared=collection.visibility in {"PUBLIC", "INTERNAL"}
        or bool(
            await session.scalar(
                select(KnowledgeACL.id).where(KnowledgeACL.collection_id == collection.id).limit(1)
            )
        ),
        pending_change_action=pending.action if pending else None,
        pending_change_id=pending.id if pending else None,
        visibility=collection.visibility,
        effective_permission=permission,
        document_count=count,
        created_at=collection.created_at,
        updated_at=collection.updated_at,
    )


async def create_collection(session, user, body):
    if (body.visibility != "PRIVATE" or body.readable_by_roles) and "ADMIN" not in user.roles:
        raise AppError(
            403, "PUBLICATION_REQUIRED", "请先创建个人知识库，再申请公开并等待管理员审批"
        )
    category = body.category_id or DEFAULT_CATEGORY_ID
    await require_category(session, user, category)
    # Legacy administrator ACL sharing is retained; the PUBLIC catalog always requires review.
    from app.models.knowledge import KnowledgeACL

    collection = KnowledgeCollection(
        name=body.name.strip(),
        description=body.description.strip(),
        created_by=user.id,
        category_id=category,
        visibility=body.visibility,
        acl_entries=[
            KnowledgeACL(principal_type="ROLE", principal_id=role, permission="READ")
            for role in sorted(set(body.readable_by_roles) - {"ADMIN"})
        ],
    )
    if not collection.name:
        raise AppError(422, "VALIDATION_ERROR", "知识库名称不能为空")
    session.add(collection)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "你已创建同名知识库") from exc
    await session.refresh(collection)
    return await collection_read(session, collection, "ADMIN")


async def locked_collection(session, identifier):
    collection = await session.scalar(
        select(KnowledgeCollection)
        .where(KnowledgeCollection.id == identifier)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not collection or collection.is_delete or collection.deleted_at:
        raise AppError(404, "NOT_FOUND", "知识库不存在")
    return collection


def require_owner(collection, user):
    if collection.created_by != user.id:
        raise AppError(403, "FORBIDDEN", "只有创建者可以管理自己的知识库")


async def require_no_pending_change(session, identifier):
    pending = await session.scalar(
        select(KnowledgeChangeRequest.id).where(
            KnowledgeChangeRequest.collection_id == identifier,
            KnowledgeChangeRequest.status == "PENDING",
        )
    )
    if pending:
        raise AppError(409, "KNOWLEDGE_CHANGE_PENDING", "撤回或删除申请正在等待领导审批")


async def publication_snapshot(session, collection):
    documents = list(
        (
            await session.scalars(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.collection_id == collection.id,
                    KnowledgeDocument.status != "DELETED",
                )
                .order_by(KnowledgeDocument.id)
            )
        ).all()
    )
    if not documents or any(doc.status != "READY" for doc in documents):
        raise AppError(
            409, "KNOWLEDGE_NOT_READY", "至少上传一份文档，且全部文档须完成索引后才能申请公开"
        )
    snapshot = {
        "name": collection.name,
        "description": collection.description,
        "category_id": str(collection.category_id),
        "category_path": await category_path(session, collection.category_id),
        "documents": [
            {
                "id": str(doc.id),
                "filename": doc.filename,
                "sha256": doc.sha256,
                "index_version": doc.index_version,
                "embedding_profile": doc.embedding_profile,
            }
            for doc in documents
        ],
    }
    signature = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    return snapshot, signature


async def publication_read(session, row):
    applicant = await get_history(session, User, row.applicant_id)
    return PublicationRead(
        id=row.id,
        collection_id=row.collection_id,
        collection_name=row.snapshot["name"],
        applicant_id=row.applicant_id,
        applicant_name=applicant.username,
        status="WITHDRAWN" if row.withdrawn_at else row.status,
        decision_status=row.status if row.reviewer_id else None,
        withdrawn_at=row.withdrawn_at,
        reason=row.reason,
        snapshot=row.snapshot,
        review_comment=row.review_comment,
        reviewer_id=row.reviewer_id,
        reviewed_at=row.reviewed_at,
        created_at=row.created_at,
    )


async def apply_publication(session, identifier, user, reason):
    collection = await locked_collection(session, identifier)
    require_owner(collection, user)
    await require_no_pending_change(session, identifier)
    if collection.visibility == "PUBLIC":
        raise AppError(409, "STATE_CONFLICT", "知识库已公开")
    pending = await session.scalar(
        select(KnowledgePublication).where(
            KnowledgePublication.collection_id == identifier,
            KnowledgePublication.status == "PENDING",
        )
    )
    if pending:
        return await publication_read(session, pending)
    snapshot, signature = await publication_snapshot(session, collection)
    row = KnowledgePublication(
        collection_id=identifier,
        applicant_id=user.id,
        reason=reason.strip(),
        snapshot=snapshot,
        signature=signature,
    )
    collection.publication_status = "PENDING"
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return await publication_read(session, row)


async def decide_publication(session, identifier, user, body):
    if "ADMIN" not in user.roles:
        raise AppError(403, "FORBIDDEN", "仅管理员可审核知识库公开申请")
    row = await get_live(session, KnowledgePublication, identifier)
    if not row:
        raise AppError(404, "NOT_FOUND", "公开申请不存在")
    collection = await locked_collection(session, row.collection_id)
    row = await session.scalar(
        select(KnowledgePublication)
        .where(KnowledgePublication.id == identifier)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row.applicant_id == user.id:
        raise AppError(403, "SELF_APPROVAL_FORBIDDEN", "不能审核自己的知识库公开申请")
    target = "APPROVED" if body.action == "APPROVE" else "REJECTED"
    if row.status != "PENDING":
        if (
            row.status == target
            and row.reviewer_id == user.id
            and row.review_comment == body.comment
        ):
            return await publication_read(session, row)
        raise AppError(409, "STATE_CONFLICT", "该公开申请已处理")
    if body.action == "APPROVE":
        _, signature = await publication_snapshot(session, collection)
        if signature != row.signature:
            raise AppError(409, "PUBLICATION_STALE", "知识库内容已变化，请撤回后重新申请")
        collection.visibility = "PUBLIC"
        collection.ever_public = True
    collection.publication_status = target
    row.status = target
    row.reviewer_id = user.id
    row.review_comment = body.comment
    row.reviewed_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(row)
    return await publication_read(session, row)


async def withdraw_publication(session, identifier, user):
    collection = await locked_collection(session, identifier)
    require_owner(collection, user)
    await require_no_pending_change(session, identifier)
    if collection.visibility == "PUBLIC":
        raise AppError(409, "APPROVAL_REQUIRED", "已公开知识库需要提交撤回申请，领导批准后方可撤回")
    await mark_publication_withdrawn(session, collection)
    await session.commit()
    await session.refresh(collection)
    return await collection_read(session, collection, "ADMIN")


async def mark_publication_withdrawn(session, collection):
    row = await session.scalar(
        select(KnowledgePublication)
        .where(
            KnowledgePublication.collection_id == collection.id,
            KnowledgePublication.status.in_(["PENDING", "APPROVED"]),
            KnowledgePublication.withdrawn_at.is_(None),
        )
        .order_by(KnowledgePublication.created_at.desc())
        .with_for_update()
        .limit(1)
    )
    if row:
        row.withdrawn_at = datetime.now(UTC)
        if row.status == "PENDING":
            row.status = "WITHDRAWN"
    collection.publication_status = "NONE"
    if collection.visibility == "PUBLIC":
        collection.visibility = "PRIVATE"
