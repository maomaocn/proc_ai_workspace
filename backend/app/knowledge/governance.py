"""Owner operations and department-reviewed removal of published knowledge."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, text

from app.core.errors import AppError
from app.db.soft_delete import get_history, get_live, soft_delete
from app.knowledge.catalog import (
    category_path,
    locked_collection,
    mark_publication_withdrawn,
    require_no_pending_change,
    require_owner,
)
from app.models.approval import AuditEvent
from app.models.identity import User
from app.models.knowledge import KnowledgeChangeRequest, KnowledgeChunk, KnowledgeDocument
from app.schemas.knowledge import KnowledgeChangeRead


def audit(session, user, collection, action, details):
    session.add(
        AuditEvent(
            actor_id=user.id,
            action=action,
            resource_type="knowledge_collection",
            resource_id=collection.id,
            request_id=uuid.uuid4(),
            after_json=details,
        )
    )


async def change_read(session, row):
    applicant = await get_history(session, User, row.applicant_id)
    approver = await get_history(session, User, row.approver_id)
    return KnowledgeChangeRead(
        id=row.id,
        collection_id=row.collection_id,
        document_id=row.document_id,
        collection_name=row.snapshot["name"],
        action=row.action,
        applicant_id=row.applicant_id,
        applicant_name=applicant.username,
        approver_id=row.approver_id,
        approver_name=approver.username,
        status=row.status,
        reason=row.reason,
        snapshot=row.snapshot,
        review_comment=row.review_comment,
        reviewed_at=row.reviewed_at,
        created_at=row.created_at,
    )


async def apply_change(session, identifier, user, body):
    collection = await locked_collection(session, identifier)
    require_owner(collection, user)
    pending = await session.scalar(
        select(KnowledgeChangeRequest).where(
            KnowledgeChangeRequest.collection_id == identifier,
            KnowledgeChangeRequest.status == "PENDING",
        )
    )
    if pending:
        if (
            pending.action == body.action
            and pending.document_id == body.document_id
            and pending.reason == body.reason
        ):
            return await change_read(session, pending)
        raise AppError(409, "KNOWLEDGE_CHANGE_PENDING", "已有撤回或删除申请正在审批，请勿重复提交")
    if body.action == "WITHDRAW_PUBLICATION":
        if collection.visibility != "PUBLIC":
            raise AppError(409, "STATE_CONFLICT", "只有已公开的知识库需要申请撤回公开")
    elif not collection.ever_public and collection.visibility != "PUBLIC":
        raise AppError(409, "STATE_CONFLICT", "从未公开的私人资料可由创建者直接删除")
    if collection.publication_status == "PENDING":
        raise AppError(409, "KNOWLEDGE_READ_ONLY", "请先取消尚未通过的公开申请")
    documents = list(
        (
            await session.scalars(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.collection_id == identifier,
                    KnowledgeDocument.status != "DELETED",
                )
                .order_by(KnowledgeDocument.id)
            )
        ).all()
    )
    if body.document_id and not any(doc.id == body.document_id for doc in documents):
        raise AppError(404, "NOT_FOUND", "目标文档不属于此知识库或已删除")
    from app.services.access import load_access

    candidates = (
        await session.scalars(
            select(User)
            .where(
                User.department_id == user.department_id,
                User.is_active.is_(True),
                User.deleted_at.is_(None),
                User.id != user.id,
            )
            .order_by(User.username)
        )
    ).all()
    approver = None
    for candidate in candidates:
        if "approval:use" in (await load_access(session, candidate)).permissions:
            approver = candidate
            break
    if approver is None:
        raise AppError(
            409, "APPROVER_CONFIGURATION_MISSING", "本部门尚未配置可审批的上级领导，请联系管理员"
        )
    row = KnowledgeChangeRequest(
        id=uuid.uuid4(),
        collection_id=identifier,
        document_id=body.document_id,
        action=body.action,
        applicant_id=user.id,
        approver_id=approver.id,
        reason=body.reason,
        status="PENDING",
        snapshot={
            "name": collection.name,
            "visibility": collection.visibility,
            "category_path": await category_path(session, collection.category_id),
            "documents": [
                {"id": str(doc.id), "filename": doc.filename, "index_version": doc.index_version}
                for doc in documents
            ],
        },
    )
    session.add(row)
    audit(
        session,
        user,
        collection,
        "knowledge.change_requested",
        {
            "change_id": str(row.id),
            "action": row.action,
            "approver_id": str(approver.id),
        },
    )
    await session.commit()
    await session.refresh(row)
    return await change_read(session, row)


async def mark_deleted(session, collection, document_id=None):
    documents = list(
        (
            await session.scalars(
                select(KnowledgeDocument)
                .where(
                    KnowledgeDocument.collection_id == collection.id,
                    KnowledgeDocument.status != "DELETED",
                    *([KnowledgeDocument.id == document_id] if document_id else []),
                )
                .order_by(KnowledgeDocument.id)
            )
        ).all()
    )
    if document_id and not documents:
        raise AppError(409, "STATE_CONFLICT", "目标文档已删除")
    # Indexing commits progress repeatedly. Hold the same advisory locks before hiding documents
    # to ensure an active worker cannot restore READY after the approval transaction commits.
    for doc in documents:
        key = int.from_bytes(doc.id.bytes[:8], "big", signed=True)
        if not await session.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": key}):
            raise AppError(409, "DOCUMENT_BUSY", "文档正在处理中，请等待完成后重试")
    for doc in documents:
        doc.is_delete = True
        doc.status = "DELETED"
        await session.execute(
            soft_delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id)
        )
        doc.error_code = "DOCUMENT_DELETE_PENDING"
    if document_id is None:
        collection.is_delete = True
        collection.deleted_at = datetime.now(UTC)
    # The caller commits its approval and the removal together while all locks are held.


async def delete_private_collection(session, identifier, user):
    collection = await locked_collection(session, identifier)
    require_owner(collection, user)
    await require_no_pending_change(session, identifier)
    if collection.ever_public or collection.visibility == "PUBLIC":
        raise AppError(409, "APPROVAL_REQUIRED", "曾公开的知识库必须经上级领导审批后才能删除")
    if collection.publication_status == "PENDING":
        raise AppError(409, "KNOWLEDGE_READ_ONLY", "请先取消尚未通过的公开申请")
    await mark_deleted(session, collection)
    audit(session, user, collection, "knowledge.collection_deleted", {"name": collection.name})
    await session.commit()


async def decide_change(session, identifier, user, body):
    row = await get_live(session, KnowledgeChangeRequest, identifier)
    if row is None:
        raise AppError(404, "NOT_FOUND", "撤回或删除申请不存在")
    # Match the lock order used by content writes and request submission.
    from app.models.knowledge import KnowledgeCollection

    collection = await session.scalar(
        select(KnowledgeCollection)
        .where(
            KnowledgeCollection.id == row.collection_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    row = await session.scalar(
        select(KnowledgeChangeRequest)
        .where(
            KnowledgeChangeRequest.id == identifier,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row.applicant_id == user.id:
        raise AppError(403, "SELF_APPROVAL_FORBIDDEN", "不能审批自己的撤回或删除申请")
    applicant = await get_history(session, User, row.applicant_id)
    if (
        row.approver_id != user.id
        or "APPROVER" not in user.roles
        or applicant.department_id != user.department_id
    ):
        raise AppError(403, "FORBIDDEN", "仅指定的本部门上级领导可审批，管理员不能代替审批")
    target = "APPROVED" if body.action == "APPROVE" else "REJECTED"
    if row.status != "PENDING":
        if row.status == target and row.review_comment == body.comment:
            return await change_read(session, row)
        raise AppError(409, "STATE_CONFLICT", "申请已处理，不能重复修改决定")
    if target == "APPROVED":
        if row.action == "WITHDRAW_PUBLICATION":
            await mark_publication_withdrawn(session, collection)
        else:
            await mark_deleted(session, collection, row.document_id)
    row.status = target
    row.review_comment = body.comment
    row.reviewed_at = datetime.now(UTC)
    audit(
        session,
        user,
        collection,
        "knowledge.change_decided",
        {
            "change_id": str(row.id),
            "action": row.action,
            "status": target,
            "comment": body.comment,
        },
    )
    await session.commit()
    await session.refresh(row)
    return await change_read(session, row)
