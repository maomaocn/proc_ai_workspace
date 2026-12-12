import uuid

from fastapi import APIRouter, Request
from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DatabaseSession
from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.knowledge.catalog import (
    apply_publication,
    collection_read,
    decide_publication,
    publication_read,
    require_category,
    require_category_manager,
    visible_categories,
    withdraw_publication,
)
from app.knowledge.category_deletion import delete_category
from app.knowledge.governance import (
    apply_change,
    change_read,
    decide_change,
    delete_private_collection,
)
from app.models.knowledge import KnowledgeCategory, KnowledgeChangeRequest, KnowledgePublication
from app.rag.permissions import require_collection_permission
from app.schemas.knowledge import (
    CategoryCreate,
    CategoryRead,
    CollectionRead,
    CollectionUpdate,
    KnowledgeChangeCreate,
    KnowledgeChangeRead,
    PublicationCreate,
    PublicationDecision,
    PublicationRead,
)

router = APIRouter(prefix="/knowledge", tags=["Knowledge Catalog"])


@router.get("/categories", response_model=list[CategoryRead])
async def list_categories(user: CurrentUser, session: DatabaseSession):
    return await visible_categories(session, user)


@router.post("/categories", response_model=CategoryRead, status_code=201)
async def create_category(body: CategoryCreate, user: CurrentUser, session: DatabaseSession):
    shared = body.scope == "SHARED"
    if shared:
        require_category_manager(user)
    await session.execute(text("SELECT pg_advisory_xact_lock(7428936011)"))
    name = " ".join(body.name.split())
    if not name:
        raise AppError(422, "VALIDATION_ERROR", "分类名称不能为空")
    if body.parent_id:
        parent = await require_category(session, user, body.parent_id)
        if shared and not parent.is_system:
            raise AppError(422, "VALIDATION_ERROR", "公共分类不能建在个人分类下")
        if not parent.is_system and parent.created_by != user.id:
            raise AppError(403, "FORBIDDEN", "不能在他人的个人分类下创建子类别")
        depth = 1
        while parent.parent_id:
            parent = await get_live(session, KnowledgeCategory, parent.parent_id)
            depth += 1
        if depth >= 6:
            raise AppError(422, "CATEGORY_TOO_DEEP", "分类最多支持六级")
    visible = await visible_categories(session, user)
    if any(
        row.name == name
        and row.parent_id == body.parent_id
        and (row.is_system if shared else not row.is_system and row.created_by == user.id)
        for row in visible
    ):
        raise AppError(409, "STATE_CONFLICT", "此层级已有同名分类")
    row = KnowledgeCategory(
        name=name, parent_id=body.parent_id, created_by=user.id, is_system=shared
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "同名分类已存在") from exc
    await session.refresh(row)
    return row


@router.patch("/categories/{category_id}", response_model=CategoryRead)
async def rename_category(
    category_id: uuid.UUID, body: CategoryCreate, user: CurrentUser, session: DatabaseSession
):
    await session.execute(text("SELECT pg_advisory_xact_lock(7428936011)"))
    await require_category(session, user, category_id)
    row = await session.scalar(
        select(KnowledgeCategory)
        .where(
            KnowledgeCategory.id == category_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if body.parent_id is not None and body.parent_id != row.parent_id:
        raise AppError(422, "VALIDATION_ERROR", "此操作只修改分类名称，不调整分类层级")
    if row.is_system:
        require_category_manager(user)
    elif row.created_by != user.id:
        raise AppError(403, "FORBIDDEN", "只能修改自己的个人分类")
    name = " ".join(body.name.split())
    if not name:
        raise AppError(422, "VALIDATION_ERROR", "分类名称不能为空")
    if any(
        other.id != row.id
        and other.name == name
        and other.parent_id == row.parent_id
        and (
            other.is_system
            if row.is_system
            else not other.is_system and other.created_by == user.id
        )
        for other in await visible_categories(session, user)
    ):
        raise AppError(409, "STATE_CONFLICT", "此层级已有同名分类")
    row.name = name
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "同名分类已存在") from exc
    await session.refresh(row)
    return row


@router.delete("/categories/{category_id}", status_code=204)
async def remove_category(
    category_id: uuid.UUID, user: CurrentUser, session: DatabaseSession, request: Request
):
    await delete_category(session, user, category_id, request.state.request_id)


@router.patch("/collections/{collection_id}", response_model=CollectionRead)
async def update_collection(
    collection_id: uuid.UUID, body: CollectionUpdate, user: CurrentUser, session: DatabaseSession
):
    row, permission = await require_collection_permission(session, user, collection_id, "ADMIN")
    await require_category(session, user, body.category_id)
    name = " ".join(body.name.split())
    if not name:
        raise AppError(422, "VALIDATION_ERROR", "知识库名称不能为空")
    row.name, row.description, row.category_id = name, body.description.strip(), body.category_id
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(409, "STATE_CONFLICT", "你已创建同名知识库") from exc
    await session.refresh(row)
    return await collection_read(session, row, permission)


@router.post(
    "/collections/{collection_id}/publication", response_model=PublicationRead, status_code=201
)
async def submit_publication(
    collection_id: uuid.UUID, body: PublicationCreate, user: CurrentUser, session: DatabaseSession
):
    return await apply_publication(session, collection_id, user, body.reason)


@router.post("/collections/{collection_id}/withdraw", response_model=CollectionRead)
async def withdraw(collection_id: uuid.UUID, user: CurrentUser, session: DatabaseSession):
    return await withdraw_publication(session, collection_id, user)


@router.get("/publications", response_model=list[PublicationRead])
async def list_publications(user: CurrentUser, session: DatabaseSession):
    query = select(KnowledgePublication).order_by(KnowledgePublication.created_at.desc())
    if "ADMIN" not in user.roles:
        query = query.where(KnowledgePublication.applicant_id == user.id)
    rows = (await session.scalars(query.limit(100))).all()
    return [await publication_read(session, row) for row in rows]


@router.post("/publications/{publication_id}/decision", response_model=PublicationRead)
async def publication_decision(
    publication_id: uuid.UUID,
    body: PublicationDecision,
    user: CurrentUser,
    session: DatabaseSession,
):
    return await decide_publication(session, publication_id, user, body)


@router.delete("/collections/{collection_id}", status_code=204)
async def delete_collection(collection_id: uuid.UUID, user: CurrentUser, session: DatabaseSession):
    await delete_private_collection(session, collection_id, user)


@router.post(
    "/collections/{collection_id}/change-requests",
    response_model=KnowledgeChangeRead,
    status_code=201,
)
async def submit_change(
    collection_id: uuid.UUID,
    body: KnowledgeChangeCreate,
    user: CurrentUser,
    session: DatabaseSession,
):
    return await apply_change(session, collection_id, user, body)


@router.get("/change-requests", response_model=list[KnowledgeChangeRead])
async def list_changes(user: CurrentUser, session: DatabaseSession):
    query = select(KnowledgeChangeRequest).order_by(KnowledgeChangeRequest.created_at.desc())
    if "ADMIN" not in user.roles:
        query = query.where(
            or_(
                KnowledgeChangeRequest.applicant_id == user.id,
                KnowledgeChangeRequest.approver_id == user.id,
            )
        )
    rows = (await session.scalars(query.limit(100))).all()
    return [await change_read(session, row) for row in rows]


@router.post("/change-requests/{change_id}/decision", response_model=KnowledgeChangeRead)
async def change_decision(
    change_id: uuid.UUID, body: PublicationDecision, user: CurrentUser, session: DatabaseSession
):
    return await decide_change(session, change_id, user, body)
