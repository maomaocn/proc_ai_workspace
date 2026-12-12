import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DatabaseSession
from app.api.v1.suppliers import SupplierManager
from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.models.approval import AuditEvent
from app.models.identity import User
from app.models.knowledge import KnowledgeACL, KnowledgeDocument
from app.models.supplier_dossier import SupplierDossierDraft, SupplierExtraction
from app.rag.permissions import accessible_collection_query, require_collection_permission
from app.schemas.common import Page
from app.schemas.supplier_dossier import DossierConfirm, DossierRead, DossierReject, ExtractionRead
from app.services.supplier_dossier import (
    confirm_dossier,
    dossier_read,
    draft_context,
    enqueue_extraction,
    extraction_read,
    reject_dossier,
)

router = APIRouter(tags=["Supplier Dossiers"])


class ReviewerGrant(BaseModel):
    reviewer_id: uuid.UUID


@router.get("/knowledge/collections/{collection_id}/supplier-reviewers")
async def reviewers(collection_id: uuid.UUID, actor: CurrentUser, session: DatabaseSession):
    await require_collection_permission(session, actor, collection_id, "READ")
    users = (
        await session.scalars(
            select(User)
            .where(User.is_active.is_(True), User.deleted_at.is_(None))
            .options(selectinload(User.role_assignments))
            .order_by(User.username)
        )
    ).all()
    from app.services.access import load_access

    users = [
        user
        for user in users
        if "supplier:manage" in (await load_access(session, user)).permissions
    ]
    grants = set(
        (
            await session.scalars(
                select(KnowledgeACL.principal_id).where(
                    KnowledgeACL.collection_id == collection_id,
                    KnowledgeACL.principal_type == "USER",
                    KnowledgeACL.permission == "READ",
                )
            )
        ).all()
    )
    return [
        {"id": str(u.id), "username": u.username, "granted": str(u.id) in grants} for u in users
    ]


@router.post("/knowledge/collections/{collection_id}/supplier-reviewers")
async def grant_reviewer(
    collection_id: uuid.UUID,
    body: ReviewerGrant,
    request: Request,
    actor: CurrentUser,
    session: DatabaseSession,
):
    await require_collection_permission(session, actor, collection_id, "ADMIN")
    reviewer = await session.scalar(
        select(User).where(User.id == body.reviewer_id).options(selectinload(User.role_assignments))
    )
    from app.services.access import load_access

    if reviewer:
        await load_access(session, reviewer)
    if not reviewer or not reviewer.is_active or "supplier:manage" not in reviewer.permissions:
        raise AppError(422, "REVIEWER_INVALID", "请选择启用的采购员账号")
    existing = await session.scalar(
        select(KnowledgeACL).where(
            KnowledgeACL.collection_id == collection_id,
            KnowledgeACL.principal_type == "USER",
            KnowledgeACL.principal_id == str(reviewer.id),
        )
    )
    if existing is None:
        session.add(
            KnowledgeACL(
                collection_id=collection_id,
                principal_type="USER",
                principal_id=str(reviewer.id),
                permission="READ",
            )
        )
        session.add(
            AuditEvent(
                actor_id=actor.id,
                action="SUPPLIER_REVIEW_ACCESS_GRANTED",
                resource_type="KNOWLEDGE_COLLECTION",
                resource_id=collection_id,
                after_json={"reviewer_id": str(reviewer.id), "permission": "READ"},
                request_id=request.state.request_id,
            )
        )
        await session.commit()
    return {"reviewer_id": str(reviewer.id), "granted": True}


@router.delete("/knowledge/collections/{collection_id}/supplier-reviewers/{reviewer_id}")
async def revoke_reviewer(
    collection_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    request: Request,
    actor: CurrentUser,
    session: DatabaseSession,
):
    await require_collection_permission(session, actor, collection_id, "ADMIN")
    rows = (
        await session.scalars(
            select(KnowledgeACL).where(
                KnowledgeACL.collection_id == collection_id,
                KnowledgeACL.principal_type == "USER",
                KnowledgeACL.principal_id == str(reviewer_id),
                KnowledgeACL.permission == "READ",
            )
        )
    ).all()
    for row in rows:
        row.is_delete = True
    if rows:
        session.add(
            AuditEvent(
                actor_id=actor.id,
                action="SUPPLIER_REVIEW_ACCESS_REVOKED",
                resource_type="KNOWLEDGE_COLLECTION",
                resource_id=collection_id,
                after_json={"reviewer_id": str(reviewer_id)},
                request_id=request.state.request_id,
            )
        )
        await session.commit()
    return {"reviewer_id": str(reviewer_id), "granted": False}


async def readable_document(session, identifier, actor):
    document = await get_live(session, KnowledgeDocument, identifier)
    if not document or document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "来源文档不存在")
    await require_collection_permission(session, actor, document.collection_id, "READ")
    return document


@router.get(
    "/knowledge/documents/{document_id}/supplier-extraction", response_model=ExtractionRead | None
)
async def get_extraction(document_id: uuid.UUID, actor: CurrentUser, session: DatabaseSession):
    document = await readable_document(session, document_id, actor)
    job = await session.scalar(
        select(SupplierExtraction).where(
            SupplierExtraction.document_id == document.id,
            SupplierExtraction.source_index_version == document.index_version,
        )
    )
    return await extraction_read(session, job, document) if job else None


@router.post(
    "/knowledge/documents/{document_id}/supplier-extraction",
    response_model=ExtractionRead,
    status_code=202,
)
async def request_extraction(document_id: uuid.UUID, actor: CurrentUser, session: DatabaseSession):
    document = await readable_document(session, document_id, actor)
    job = await enqueue_extraction(session, document)
    if job.status == "FAILED":
        job.status, job.error_code, job.finished_at = "PENDING", None, None
    await session.commit()
    await session.refresh(job)
    return await extraction_read(session, job, document)


@router.get("/supplier-dossiers", response_model=Page[DossierRead])
async def list_dossiers(
    actor: SupplierManager,
    session: DatabaseSession,
    status: Literal["PENDING", "CONFIRMED", "REJECTED", "ALL"] = "PENDING",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    document_id: uuid.UUID | None = None,
):
    libraries = (await session.scalars(accessible_collection_query(actor))).unique().all()
    conditions = [
        KnowledgeDocument.collection_id.in_([c.id for c in libraries]),
        KnowledgeDocument.status == "READY",
        SupplierExtraction.status == "READY",
        KnowledgeDocument.index_version == SupplierExtraction.source_index_version,
        KnowledgeDocument.sha256 == SupplierExtraction.source_sha256,
    ]
    if status != "ALL":
        conditions.append(SupplierDossierDraft.status == status)
    if document_id:
        conditions.append(KnowledgeDocument.id == document_id)
    base = (
        select(SupplierDossierDraft, SupplierExtraction, KnowledgeDocument)
        .join(SupplierExtraction, SupplierDossierDraft.extraction_id == SupplierExtraction.id)
        .join(KnowledgeDocument, SupplierExtraction.document_id == KnowledgeDocument.id)
        .where(*conditions)
    )
    total = await session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = (
        await session.execute(
            base.order_by(SupplierDossierDraft.created_at.desc(), SupplierDossierDraft.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return {
        "items": [await dossier_read(session, *row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/supplier-dossiers/{draft_id}", response_model=DossierRead)
async def get_dossier(draft_id: uuid.UUID, actor: CurrentUser, session: DatabaseSession):
    return await dossier_read(session, *(await draft_context(session, draft_id, actor)))


@router.post("/supplier-dossiers/{draft_id}/confirm", response_model=DossierRead)
async def confirm(
    draft_id: uuid.UUID,
    body: DossierConfirm,
    request: Request,
    actor: SupplierManager,
    session: DatabaseSession,
):
    return await confirm_dossier(session, draft_id, actor, body, request.state.request_id)


@router.post("/supplier-dossiers/{draft_id}/reject", response_model=DossierRead)
async def reject(
    draft_id: uuid.UUID,
    body: DossierReject,
    request: Request,
    actor: SupplierManager,
    session: DatabaseSession,
):
    return await reject_dossier(session, draft_id, actor, body, request.state.request_id)
