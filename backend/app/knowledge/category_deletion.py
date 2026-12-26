"""Remove a category while retaining its libraries, children and conversation history."""

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.knowledge.catalog import require_category, require_category_manager
from app.models.approval import AuditEvent
from app.models.chat import ChatSession
from app.models.knowledge import DEFAULT_CATEGORY_ID, KnowledgeCategory, KnowledgeCollection


async def delete_category(session, user, identifier, request_id):
    # Category creation and renaming use the same lock to protect sibling namespaces.
    await session.execute(text("SELECT pg_advisory_xact_lock(7428936011)"))
    row = await session.scalar(
        select(KnowledgeCategory)
        .where(KnowledgeCategory.id == identifier)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "分类已删除或不存在")
    await require_category(session, user, identifier)
    if row.is_system:
        require_category_manager(user)
    elif row.created_by != user.id:
        raise AppError(403, "FORBIDDEN", "只能删除自己的个人分类")
    if row.is_system and row.created_by is None:
        raise AppError(409, "PROTECTED_CATEGORY", "系统预置分类不能删除，可删除自己新增的分类")

    row.is_delete = True
    await session.flush()
    parent_id = row.parent_id
    destination_id = parent_id or DEFAULT_CATEGORY_ID
    rows = list(
        (await session.scalars(select(KnowledgeCategory).order_by(KnowledgeCategory.id))).all()
    )
    siblings = [item for item in rows if item.parent_id == parent_id and item.id != identifier]
    children = [item for item in rows if item.parent_id == identifier]
    renamed = []
    for child in children:
        original = child.name
        number = 2
        while any(
            other.name == child.name
            and ((child.is_system and other.is_system) or child.created_by == other.created_by)
            for other in siblings
        ):
            suffix = f"（{number}）"
            child.name = original[: 80 - len(suffix)] + suffix
            number += 1
        child.parent_id = parent_id
        siblings.append(child)
        if child.name != original:
            renamed.append({"id": str(child.id), "before": original, "after": child.name})
    await session.flush()

    moved_libraries = await session.execute(
        update(KnowledgeCollection)
        .where(KnowledgeCollection.category_id == identifier)
        .values(category_id=destination_id, updated_at=KnowledgeCollection.updated_at)
        .execution_options(include_deleted=True)
    )
    moved_chats = await session.execute(
        update(ChatSession)
        .where(ChatSession.knowledge_category_id == identifier)
        .values(knowledge_category_id=parent_id, updated_at=ChatSession.updated_at)
        .execution_options(include_deleted=True)
    )
    session.add(
        AuditEvent(
            actor_id=user.id,
            action="knowledge.category_deleted",
            resource_type="knowledge_category",
            resource_id=identifier,
            request_id=request_id,
            before_json={
                "name": row.name,
                "parent_id": str(parent_id) if parent_id else None,
                "is_system": row.is_system,
                "created_by": str(row.created_by) if row.created_by else None,
            },
            after_json={
                "collection_category_id": str(destination_id),
                "child_parent_id": str(parent_id) if parent_id else None,
                "children_moved": len(children),
                "collections_moved": moved_libraries.rowcount,
                "conversations_updated": moved_chats.rowcount,
                "renamed_children": renamed,
            },
        )
    )
    row.is_delete = True
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "分类引用发生变化，请刷新后重试") from exc
