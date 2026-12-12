import asyncio
import hashlib
import subprocess
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DatabaseSession
from app.core.config import settings
from app.core.errors import AppError
from app.db.soft_delete import get_live
from app.knowledge.guide import build_guide
from app.models.knowledge import (
    KnowledgeChangeRequest,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgePageReview,
)
from app.rag.embedding import embedding_profile
from app.rag.loader import clean_text, read_pdf_page, validate_file
from app.rag.locking import document_lock
from app.rag.pdf_recovery import render_evidence
from app.rag.permissions import (
    accessible_collection_query,
    collection_permission,
    require_collection_permission,
)
from app.rag.progress import progress_events
from app.rag.service import knowledge_service
from app.schemas.common import Page
from app.schemas.knowledge import (
    BatchUploadResponse,
    CollectionCreate,
    CollectionRead,
    DocumentDetail,
    DocumentGuide,
    DocumentPageReviewWrite,
    DocumentPageText,
    DocumentRead,
    IndexSettings,
    SearchRequest,
    SearchResponse,
    UploadResult,
)

router = APIRouter(prefix="/knowledge", tags=["Knowledge"])


def default_index_settings() -> IndexSettings:
    return IndexSettings(
        split_mode=settings.knowledge_split_mode,
        chunk_size=settings.knowledge_chunk_size,
        chunk_overlap=settings.knowledge_chunk_overlap,
    )


def parse_index_settings(raw: str | None) -> IndexSettings:
    try:
        return IndexSettings.model_validate_json(raw) if raw else default_index_settings()
    except ValueError as exc:
        raise AppError(400, "VALIDATION_ERROR", "切分配置无效，请检查方式、长度和重叠范围") from exc


@router.get("/configuration")
async def knowledge_configuration(user: CurrentUser) -> dict:
    return {
        "model_provider": settings.model_provider,
        "chat_model": settings.ollama_chat_model if settings.model_provider == "ollama" else "mock",
        "embedding_provider": settings.embedding_provider,
        "embedding_model": settings.ollama_embedding_model
        if settings.embedding_provider == "ollama"
        else "mock-hash",
        "default_index_settings": default_index_settings().model_dump(),
        "max_upload_files": settings.knowledge_max_upload_files,
        "max_file_bytes": settings.knowledge_max_file_bytes,
        "max_batch_bytes": settings.knowledge_max_batch_bytes,
        "split_modes": ["recursive", "fixed", "overlap", "paragraph", "semantic"],
    }


@router.get("/collections", response_model=list[CollectionRead])
async def list_collections(
    user: CurrentUser,
    session: DatabaseSession,
) -> list[CollectionRead]:
    collections = list((await session.scalars(accessible_collection_query(user))).all())
    from app.knowledge.catalog import collection_read

    results = []
    for collection in collections:
        _, permission = await collection_permission(session, user, collection.id)
        results.append(await collection_read(session, collection, permission))
    return results


@router.get("/collections/{collection_id}/events")
async def stream_knowledge_progress(
    collection_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
    document_id: uuid.UUID | None = None,
) -> StreamingResponse:
    await require_collection_permission(session, user, collection_id, "READ")
    if document_id is not None:
        exists = await session.scalar(
            select(KnowledgeDocument.id).where(
                KnowledgeDocument.id == document_id,
                KnowledgeDocument.collection_id == collection_id,
                KnowledgeDocument.status != "DELETED",
            )
        )
        if exists is None:
            raise AppError(404, "NOT_FOUND", "文档不存在")
    user_id = user.id
    auth_version = user.auth_version
    # Release the authentication query's connection before the stream starts.
    await session.commit()
    return StreamingResponse(
        progress_events(collection_id, user_id, document_id, auth_version=auth_version),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/collections", response_model=CollectionRead, status_code=201)
async def create_collection(
    body: CollectionCreate,
    user: CurrentUser,
    session: DatabaseSession,
) -> CollectionRead:
    from app.knowledge.catalog import create_collection as create

    return await create(session, user, body)


@router.get("/documents", response_model=Page[DocumentRead])
async def list_documents(
    user: CurrentUser,
    session: DatabaseSession,
    collection_id: uuid.UUID,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[DocumentRead]:
    await require_collection_permission(session, user, collection_id, "READ")
    filters = (
        KnowledgeDocument.collection_id == collection_id,
        KnowledgeDocument.status != "DELETED",
    )
    total = (
        await session.scalar(select(func.count()).select_from(KnowledgeDocument).where(*filters))
        or 0
    )
    documents = list(
        (
            await session.execute(
                select(KnowledgeDocument, func.count(KnowledgeChunk.id))
                .outerjoin(KnowledgeChunk, KnowledgeChunk.document_id == KnowledgeDocument.id)
                .where(*filters)
                .group_by(KnowledgeDocument.id)
                .options(selectinload(KnowledgeDocument.uploader))
                .order_by(KnowledgeDocument.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
    )
    return Page(
        items=[_document_read(document, count) for document, count in documents],
        page=page,
        page_size=page_size,
        total=total,
    )


async def persist_upload(
    user: CurrentUser,
    session: DatabaseSession,
    collection_id: uuid.UUID,
    file: UploadFile,
    config: IndexSettings,
) -> KnowledgeDocument:
    await require_collection_permission(session, user, collection_id, "WRITE")
    content = await file.read(settings.knowledge_max_file_bytes + 1)
    filename, mime_type = validate_file(
        file.filename,
        file.content_type,
        content,
        settings.knowledge_max_file_bytes,
    )
    digest = hashlib.sha256(content).hexdigest()
    duplicate = await session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.collection_id == collection_id,
            KnowledgeDocument.sha256 == digest,
            KnowledgeDocument.status != "DELETED",
        )
    )
    if duplicate is not None:
        raise AppError(
            409,
            "STATE_CONFLICT",
            "相同内容的文档已存在",
            {"document_id": str(duplicate.id)},
        )

    document_id = uuid.uuid4()
    upload_dir = Path(settings.knowledge_upload_dir)
    storage_path = upload_dir / f"{document_id}{Path(filename).suffix.lower()}"
    try:
        await asyncio.to_thread(upload_dir.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(storage_path.write_bytes, content)
    except OSError as exc:
        raise AppError(503, "TOOL_UNAVAILABLE", "文档存储不可用") from exc

    document = KnowledgeDocument(
        id=document_id,
        collection_id=collection_id,
        filename=filename,
        sha256=digest,
        mime_type=mime_type,
        size_bytes=len(content),
        storage_path=str(storage_path.resolve()),
        status="PENDING",
        uploaded_by=user.id,
        index_version=1,
        index_settings=config.model_dump(),
    )
    session.add(document)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        storage_path.unlink(missing_ok=True)
        raise AppError(409, "STATE_CONFLICT", "相同内容的文档已存在") from exc
    return await knowledge_service.get_document(session, document.id)


@router.post("/documents/batch", response_model=BatchUploadResponse, status_code=202)
async def upload_documents(
    user: CurrentUser,
    session: DatabaseSession,
    collection_id: Annotated[uuid.UUID, Form()],
    files: Annotated[list[UploadFile], File()],
    index_settings: Annotated[str | None, Form()] = None,
) -> BatchUploadResponse:
    await require_collection_permission(session, user, collection_id, "WRITE")
    if not 1 <= len(files) <= settings.knowledge_max_upload_files:
        raise AppError(
            400, "VALIDATION_ERROR", f"每批允许 1～{settings.knowledge_max_upload_files} 个文件"
        )
    config = parse_index_settings(index_settings)
    results = []
    total = 0
    for file in files:
        try:
            # Spooled UploadFile reports its actual received size; never trust Content-Length.
            total += file.size or 0
            if total > settings.knowledge_max_batch_bytes:
                raise AppError(413, "BATCH_TOO_LARGE", "本批文件总大小超过限制，请分批上传")
            document = await persist_upload(user, session, collection_id, file, config)
            results.append(
                UploadResult(filename=document.filename, document=_document_read(document))
            )
        except AppError as exc:
            await session.rollback()
            # Rollback expires the ORM identity map, including the authenticated user's roles.
            # Reload explicitly before validating the next file in this same request.
            await session.refresh(user)
            results.append(
                UploadResult(
                    filename=file.filename or "未命名",
                    error_code=exc.code,
                    message=exc.message,
                )
            )
        finally:
            await file.close()
    accepted = sum(item.error_code is None for item in results)
    return BatchUploadResponse(items=results, accepted=accepted, rejected=len(results) - accepted)


@router.get("/documents/{document_id}", response_model=DocumentDetail)
async def get_document(
    document_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
) -> DocumentDetail:
    document = await knowledge_service.get_document(session, document_id)
    if document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "文档不存在")
    collection, permission = await require_collection_permission(
        session, user, document.collection_id, "READ"
    )
    base = _document_read(document)
    return DocumentDetail(
        **base.model_dump(),
        chunks=document.chunks,
        effective_permission=permission,
        collection_locked=collection.visibility == "PUBLIC"
        or collection.publication_status == "PENDING"
        or bool(
            await session.scalar(
                select(KnowledgeChangeRequest.id).where(
                    KnowledgeChangeRequest.collection_id == collection.id,
                    KnowledgeChangeRequest.status == "PENDING",
                )
            )
        ),
    )


@router.get("/documents/{document_id}/file", response_class=FileResponse)
async def get_document_file(
    document_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
) -> FileResponse:
    document = await get_live(session, KnowledgeDocument, document_id)
    if document is None or document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "文档不存在")
    await require_collection_permission(session, user, document.collection_id, "READ")
    path = Path(document.storage_path)
    if not await asyncio.to_thread(path.is_file):
        raise AppError(404, "SOURCE_FILE_UNAVAILABLE", "原始文件不可用，仍可查看已索引片段")
    # Markdown/TXT must remain inert text, even when an upload contains HTML.
    media_type = "application/pdf" if path.suffix.lower() == ".pdf" else "text/plain"
    return FileResponse(
        path,
        media_type=media_type,
        filename=document.filename,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/documents/{document_id}/guide", response_model=DocumentGuide)
async def get_document_guide(
    document_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
) -> DocumentGuide:
    document = await get_live(session, KnowledgeDocument, document_id)
    if document is None or document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "文档不存在")
    await require_collection_permission(session, user, document.collection_id, "READ")
    if document.status != "READY":
        raise AppError(409, "DOCUMENT_NOT_READY", "文档尚未完成索引，暂不能生成内容导览")
    chunks = list(
        (
            await session.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.document_id == document.id)
                .order_by(KnowledgeChunk.chunk_index)
            )
        ).all()
    )
    return build_guide(document, chunks)


async def page_review(session, document_id, page_number):
    return await session.scalar(
        select(KnowledgePageReview)
        .where(
            KnowledgePageReview.document_id == document_id,
            KnowledgePageReview.page_number == page_number,
        )
        .order_by(KnowledgePageReview.index_version.desc())
        .limit(1)
    )


async def page_source(document, page_number):
    if document.mime_type != "application/pdf" or page_number < 1:
        raise AppError(422, "VALIDATION_ERROR", "请选择有效的原始 PDF 页码")
    if document.status not in {"READY", "FAILED"}:
        raise AppError(409, "DOCUMENT_NOT_READY", "请等待当前识别或索引完成")
    try:
        return await asyncio.to_thread(read_pdf_page, Path(document.storage_path), page_number)
    except AppError:
        raise
    except FileNotFoundError as exc:
        raise AppError(404, "SOURCE_FILE_UNAVAILABLE", "原始 PDF 不可用") from exc
    except Exception as exc:
        raise AppError(422, "DOCUMENT_PARSE_FAILED", "无法读取该 PDF 页面") from exc


@router.get("/documents/{document_id}/pages/{page_number}/text", response_model=DocumentPageText)
async def get_page_text(
    document_id: uuid.UUID, page_number: int, user: CurrentUser, session: DatabaseSession
) -> DocumentPageText:
    document = await get_live(session, KnowledgeDocument, document_id)
    if document is None or document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "文档不存在")
    await require_collection_permission(session, user, document.collection_id, "READ")
    original, source = await page_source(document, page_number)
    review = await page_review(session, document_id, page_number)
    return DocumentPageText(
        page_number=page_number,
        index_version=document.index_version,
        source=review.source if review else source,
        original_text=review.original_text if review else original,
        reviewed_text=review.reviewed_text if review else None,
        reviewed_at=review.created_at if review else None,
    )


@router.get("/documents/{document_id}/ocr-evidence/{attempt_index}")
async def get_ocr_evidence(
    document_id: uuid.UUID,
    attempt_index: int,
    user: CurrentUser,
    session: DatabaseSession,
    index_version: Annotated[int, Query(ge=1)],
) -> Response:
    document = await get_live(session, KnowledgeDocument, document_id)
    if document is None or document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "文档不存在")
    await require_collection_permission(session, user, document.collection_id, "READ")
    if document.index_version != index_version or document.status not in {"READY", "FAILED"}:
        raise AppError(409, "STATE_CONFLICT", "索引版本已更新，请重新读取识别记录")
    trace = (document.index_stats or {}).get("ocr_trace", [])
    attempt = trace[attempt_index] if 0 <= attempt_index < len(trace) else {}
    crop = attempt.get("crop")
    if attempt.get("strategy") != "OLLAMA_FIELD_REVIEW" or not crop:
        raise AppError(404, "NOT_FOUND", "该次识别没有原图局部")
    try:
        image = await asyncio.to_thread(
            render_evidence,
            Path(document.storage_path),
            attempt["page"],
            crop["scale"],
            tuple(crop["bounds"]),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise AppError(422, "DOCUMENT_PARSE_FAILED", "无法渲染原图局部") from exc
    return Response(
        image,
        media_type="image/png",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.put("/documents/{document_id}/pages/{page_number}/text-review", status_code=202)
async def save_page_text_review(
    document_id: uuid.UUID,
    page_number: int,
    body: DocumentPageReviewWrite,
    user: CurrentUser,
    session: DatabaseSession,
) -> DocumentRead:
    document = await get_live(session, KnowledgeDocument, document_id)
    if document is None or document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "文档不存在")
    await require_collection_permission(session, user, document.collection_id, "WRITE")
    reviewed = clean_text(body.text)
    if not reviewed:
        raise AppError(422, "VALIDATION_ERROR", "校准文本不能为空")
    async with document_lock(document_id):
        document = await knowledge_service.get_document(session, document_id)
        previous = await page_review(session, document_id, page_number)
        if (
            previous
            and previous.reviewed_text == reviewed
            and previous.index_version == document.index_version
            and body.index_version in {document.index_version - 1, document.index_version}
        ):
            return _document_read(document)
        if document.index_version != body.index_version:
            raise AppError(409, "STATE_CONFLICT", "索引版本已更新，请重新读取该页后再校准")
        original, source = await page_source(document, page_number)
        session.add(
            KnowledgePageReview(
                document_id=document_id,
                page_number=page_number,
                index_version=document.index_version + 1,
                original_text=previous.original_text if previous else original,
                reviewed_text=reviewed,
                source=previous.source if previous else source,
                reviewed_by=user.id,
            )
        )
        await knowledge_service.queue_reindex(session, document)
        return _document_read(await knowledge_service.get_document(session, document_id))


@router.post("/documents/{document_id}/reindex", response_model=DocumentRead)
async def reindex_document(
    document_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
    response: Response,
    config: IndexSettings | None = None,
    background: bool = False,
) -> DocumentRead:
    document = await knowledge_service.get_document(session, document_id)
    await require_collection_permission(session, user, document.collection_id, "ADMIN")
    indexed = await knowledge_service.reindex_document(session, document, config, background)
    if background:
        response.status_code = 202
    return _document_read(indexed)


@router.delete("/documents/{document_id}", response_model=DocumentRead)
async def delete_document(
    document_id: uuid.UUID,
    user: CurrentUser,
    session: DatabaseSession,
) -> DocumentRead:
    document = await knowledge_service.get_document(session, document_id)
    collection, _ = await require_collection_permission(
        session, user, document.collection_id, "ADMIN"
    )
    if collection.ever_public:
        raise AppError(409, "APPROVAL_REQUIRED", "曾公开知识库的文档需经领导审批后才能删除")
    if document.status == "DELETED":
        raise AppError(404, "NOT_FOUND", "文档不存在")
    deleted = await knowledge_service.delete_document(session, document)
    return _document_read(deleted)


@router.post("/search", response_model=SearchResponse)
async def search_knowledge(
    body: SearchRequest,
    user: CurrentUser,
    session: DatabaseSession,
) -> SearchResponse:
    await require_collection_permission(session, user, body.collection_id, "READ")
    return await knowledge_service.search(session, body.collection_id, body.query, body.top_k)


def _document_read(document: KnowledgeDocument, chunk_count: int | None = None) -> DocumentRead:
    return DocumentRead(
        is_delete=document.is_delete,
        id=document.id,
        collection_id=document.collection_id,
        filename=document.filename,
        sha256=document.sha256,
        mime_type=document.mime_type,
        size_bytes=document.size_bytes,
        status=document.status,
        uploaded_by=document.uploaded_by,
        uploader=document.uploader,
        index_version=document.index_version,
        error_code=document.error_code,
        chunk_count=len(document.chunks) if chunk_count is None else chunk_count,
        index_settings=document.index_settings,
        index_stage=document.index_stage,
        index_progress=document.index_progress,
        index_stats=document.index_stats,
        embedding_profile=document.embedding_profile,
        requires_reindex=(
            document.status == "READY" and document.embedding_profile != embedding_profile()
        ),
        created_at=document.created_at,
        updated_at=document.updated_at,
    )
