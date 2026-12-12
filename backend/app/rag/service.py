import asyncio
import hashlib
import logging
import time
import uuid
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.errors import AppError
from app.db.soft_delete import get_history, get_live, soft_delete
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument, KnowledgePageReview
from app.rag.chunker import chunk_pages, semantic_chunk_pages
from app.rag.embedding import embedding_profile, get_embedding_provider, tokenize
from app.rag.loader import ExtractedPage, load_document
from app.rag.locking import document_lock, pdf_text_lock
from app.rag.pdf_deduplication import PDF_TEXT_SHA256, find_pdf_text_duplicate, pdf_text_digest
from app.rag.supplier_search import supplier_response
from app.rag.vector_store import get_vector_store
from app.schemas.knowledge import IndexSettings, SearchHit, SearchResponse

logger = logging.getLogger(__name__)


class KnowledgeService:
    """Coordinates the two halves of RAG: offline indexing and online retrieval."""

    async def index_document(
        self,
        session: AsyncSession,
        document_id: uuid.UUID,
    ) -> KnowledgeDocument:
        async with document_lock(document_id) as connection, AsyncExitStack() as locks:
            document = await self.get_document(session, document_id)
            if document.status not in {"PENDING", "INDEXING"}:
                return document
            try:
                async with asyncio.timeout(settings.knowledge_index_timeout_seconds):
                    return await self._index_document(session, document, connection, locks)
            except TimeoutError as exc:
                # Publish timeout while still holding the lock; another worker must never
                # reclaim PENDING in the gap between cancellation and the FAILED update.
                await session.rollback()
                failed = await get_live(session, KnowledgeDocument, document_id)
                if failed is not None:
                    failed.status = "FAILED"
                    failed.index_stage = "FAILED"
                    failed.error_code = "DOCUMENT_INDEX_TIMEOUT"
                    await session.commit()
                raise AppError(
                    504, "DOCUMENT_INDEX_TIMEOUT", "文档处理超时，请调整配置后重试"
                ) from exc

    async def _progress(
        self,
        session: AsyncSession,
        document: KnowledgeDocument,
        stage: str,
        progress: int,
    ) -> None:
        document.index_stage = stage
        document.index_progress = progress
        await session.commit()

    async def _parse_document(
        self, session: AsyncSession, document: KnowledgeDocument, reviewed_pages: set[int]
    ):
        loop = asyncio.get_running_loop()
        recovery = asyncio.Event()
        stopped = Event()
        parse = asyncio.create_task(
            asyncio.to_thread(
                load_document,
                document.filename,
                Path(document.storage_path),
                stopped,
                lambda: loop.call_soon_threadsafe(recovery.set),
                reviewed_pages=reviewed_pages,
            )
        )
        recovery_started = asyncio.create_task(recovery.wait())
        try:
            await asyncio.wait({parse, recovery_started}, return_when=asyncio.FIRST_COMPLETED)
            if recovery.is_set() and not parse.done():
                await self._progress(session, document, "OCR", 10)
            return await parse
        finally:
            stopped.set()
            recovery_started.cancel()
            if not parse.done():
                parse.cancel()

    async def _index_document(
        self,
        session: AsyncSession,
        document: KnowledgeDocument,
        connection: AsyncConnection,
        locks: AsyncExitStack,
    ) -> KnowledgeDocument:
        document_id = document.id
        version = document.index_version
        started = time.perf_counter()
        old_profile = document.embedding_profile or "legacy"
        old_ids = [chunk.vector_id for chunk in document.chunks]
        stats = {
            "started_at": datetime.now(UTC).isoformat(),
            "completed_chunks": 0,
            "written_chunks": 0,
        }
        document.index_stats = stats.copy()
        document.status = "INDEXING"
        document.error_code = None
        await self._progress(session, document, "PARSING", 5)
        vector_ids: list[str] = []
        store = None
        try:
            reviews = (
                await session.scalars(
                    select(KnowledgePageReview)
                    .where(KnowledgePageReview.document_id == document_id)
                    .distinct(KnowledgePageReview.page_number)
                    .order_by(
                        KnowledgePageReview.page_number, KnowledgePageReview.index_version.desc()
                    )
                )
            ).all()
            await session.commit()
            pages, parsed_stats = await self._parse_document(
                session, document, {review.page_number for review in reviews}
            )
            if reviews:
                by_page = {page.page_number: page for page in pages}
                for review in reviews:
                    by_page[review.page_number] = ExtractedPage(
                        review.page_number, review.reviewed_text
                    )
                pages = [by_page[number] for number in sorted(by_page)]
                stats["reviewed_pages"] = sorted(review.page_number for review in reviews)
                stats["page_review_ids"] = {
                    str(review.page_number): str(review.id) for review in reviews
                }
            stats.update(parsed_stats)
            stats["parse_s"] = round(time.perf_counter() - started, 4)
            if document.mime_type == "application/pdf":
                digest = pdf_text_digest(pages, stats)
                stats[PDF_TEXT_SHA256] = digest
                if digest:
                    await locks.enter_async_context(
                        pdf_text_lock(connection, document.collection_id, digest)
                    )
                    duplicate = await find_pdf_text_duplicate(session, document, digest)
                    if duplicate:
                        if old_ids:
                            old_store = await asyncio.to_thread(get_vector_store, old_profile)
                            await old_store.delete_ids(old_ids)
                            await session.execute(
                                soft_delete(KnowledgeChunk).where(
                                    KnowledgeChunk.document_id == document_id
                                )
                            )
                        existing_id, existing_filename = duplicate
                        document.index_stats = {
                            **stats,
                            "duplicate_document_id": existing_id,
                            "duplicate_filename": existing_filename,
                            "chunk_count": 0,
                            "total_s": round(time.perf_counter() - started, 4),
                        }
                        document.status = "FAILED"
                        document.error_code = "DOCUMENT_DUPLICATE_TEXT"
                        document.embedding_profile = None
                        await self._progress(session, document, "DUPLICATE", 100)
                        return await self.get_document(session, document_id)
            config = IndexSettings.model_validate(document.index_settings)
            provider = get_embedding_provider()
            before = time.perf_counter()
            document.index_stats = stats.copy()
            await self._progress(session, document, "SPLITTING", 20)
            if config.split_mode == "semantic":
                chunks = await semantic_chunk_pages(
                    pages, config.chunk_size, config.semantic_threshold, provider
                )
            else:
                chunks = await asyncio.to_thread(
                    chunk_pages, pages, config.chunk_size, config.chunk_overlap, config.split_mode
                )
            if not chunks:
                raise AppError(422, "DOCUMENT_EMPTY", "文档没有可索引文本")
            stats["split_s"] = round(time.perf_counter() - before, 4)
            stats["chunk_count"] = len(chunks)
            stats["total_chunks"] = len(chunks)
            stats["page_count"] = len(pages)
            document.index_stats = stats.copy()
            await self._progress(session, document, "EMBEDDING", 30)
            before = time.perf_counter()
            profile = embedding_profile()
            store = await asyncio.to_thread(get_vector_store, profile)
            chunk_hashes = [hashlib.sha256(chunk.content.encode()).hexdigest() for chunk in chunks]
            texts = {key: chunk.content for key, chunk in zip(chunk_hashes, chunks, strict=True)}
            vectors = await store.cached_vectors(list(texts))
            stats["reused_texts"] = len(vectors)
            stats["completed_chunks"] = sum(key in vectors for key in chunk_hashes)
            document.index_stats = stats.copy()
            await self._progress(session, document, "EMBEDDING", 30)
            missing = [key for key in texts if key not in vectors]
            # Bound memory and persist progress after each wave, with concurrent batches inside.
            wave = settings.embedding_batch_size * settings.embedding_concurrency
            for start in range(0, len(missing), wave):
                keys = missing[start : start + wave]
                batch_vectors = await provider.embed_documents([texts[key] for key in keys])
                vectors.update(zip(keys, batch_vectors, strict=True))
                stats["completed_chunks"] = sum(key in vectors for key in chunk_hashes)
                stats["embedded_texts"] = min(start + len(keys), len(missing))
                stats["embedding_s"] = round(time.perf_counter() - before, 4)
                document.index_stats = stats.copy()
                await self._progress(
                    session,
                    document,
                    "EMBEDDING",
                    30 + int(45 * (start + len(keys)) / len(missing)),
                )
            stats["embedded_texts"] = len(missing)
            stats["embedding_s"] = round(time.perf_counter() - before, 4)
            before = time.perf_counter()
            document.index_stats = stats.copy()
            await self._progress(session, document, "WRITING", 80)
            records = []
            for chunk in chunks:
                records.append(
                    {
                        "id": uuid.uuid4(),
                        "document_id": document_id,
                        "chunk_index": chunk.index,
                        "content": chunk.content,
                        "page_number": chunk.page_number,
                        "vector_id": f"{document_id}:{version}:{chunk.index}",
                    }
                )
            size = settings.knowledge_index_batch_size
            for start in range(0, len(records), size):
                batch = records[start : start + size]
                hashes = [
                    hashlib.sha256(record["content"].encode()).hexdigest() for record in batch
                ]
                ids = [record["vector_id"] for record in batch]
                # Track before writing, so a partially failed upsert is also cleaned up.
                vector_ids.extend(ids)
                await store.upsert(
                    ids=ids,
                    embeddings=[vectors[key] for key in hashes],
                    documents=[record["content"] for record in batch],
                    metadatas=[
                        {
                            "collection_id": str(document.collection_id),
                            "document_id": str(document_id),
                            "chunk_id": str(record["id"]),
                            "chunk_index": record["chunk_index"],
                            "page_number": record["page_number"] or 0,
                            "content_hash": digest,
                        }
                        for record, digest in zip(batch, hashes, strict=True)
                    ],
                )
                stats["written_chunks"] = start + len(batch)
                document.index_stats = stats.copy()
                await self._progress(
                    session, document, "WRITING", 80 + int(15 * (start + len(batch)) / len(records))
                )
            # One bulk SQL transaction publishes the new generation. Partial vectors remain
            # invisible while status != READY and are never accepted without matching DB rows.
            await session.execute(
                soft_delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
            )
            for start in range(0, len(records), size):
                await session.execute(insert(KnowledgeChunk), records[start : start + size])
            stats["write_s"] = round(time.perf_counter() - before, 4)
            stats["total_s"] = round(time.perf_counter() - started, 4)
            document.embedding_profile = profile
            document.index_stats = stats
            document.status = "READY"
            await self._progress(session, document, "READY", 100)
        except (Exception, asyncio.CancelledError) as exc:
            # Avoid logging exception strings: SQLAlchemy errors can include raw document text.
            logger.warning(
                "knowledge.index_error",
                extra={
                    "event_data": {
                        "document_id": str(document_id),
                        "error_type": type(exc).__name__,
                    }
                },
            )
            await session.rollback()
            if store is not None:
                await store.delete_ids(vector_ids)
            failed = await get_live(session, KnowledgeDocument, document_id)
            if failed is not None:
                if isinstance(exc, AppError):
                    stats.update(exc.details.get("index_stats", {}))
                # Cancelled jobs are durable and picked up after restart.
                failed.status = "PENDING" if isinstance(exc, asyncio.CancelledError) else "FAILED"
                failed.index_stage = "QUEUED" if failed.status == "PENDING" else "FAILED"
                stats["total_s"] = round(time.perf_counter() - started, 4)
                failed.index_stats = stats.copy()
                if failed.status == "PENDING":
                    failed.index_progress = 0
                failed.error_code = None if failed.status == "PENDING" else _error_code(exc)
                await session.commit()
            if isinstance(exc, AppError | asyncio.CancelledError):
                raise
            raise AppError(422, "DOCUMENT_INDEX_FAILED", "文档索引失败") from exc
        # Clean obsolete vectors only after publishing the replacement successfully.
        obsolete = [key for key in old_ids if key not in vector_ids or old_profile != profile]
        if obsolete:
            old_store = await asyncio.to_thread(get_vector_store, old_profile)
            await old_store.delete_ids(obsolete)
        from app.services.supplier_dossier import enqueue_extraction

        await enqueue_extraction(session, document)
        await session.commit()
        return await self.get_document(session, document_id)

    async def reindex_document(
        self,
        session: AsyncSession,
        document: KnowledgeDocument,
        config: IndexSettings | None = None,
        background: bool = False,
    ) -> KnowledgeDocument:
        document_id = document.id
        async with document_lock(document_id):
            document = await self.get_document(session, document_id)
            if document.status in {"DELETED", "PENDING", "INDEXING"}:
                raise AppError(409, "STATE_CONFLICT", "当前文档状态不允许重建索引")
            await self.queue_reindex(session, document, config)
        if background:
            return await self.get_document(session, document_id)
        return await self.index_document(session, document_id)

    async def queue_reindex(
        self,
        session: AsyncSession,
        document: KnowledgeDocument,
        config: IndexSettings | None = None,
    ) -> None:
        """Start a document generation while the caller holds its advisory lock."""
        document.index_version += 1
        if config is not None:
            document.index_settings = config.model_dump()
        document.status = "PENDING"
        document.error_code = None
        document.index_stats = {}
        await self._progress(session, document, "QUEUED", 0)

    async def delete_document(
        self,
        session: AsyncSession,
        document: KnowledgeDocument,
    ) -> KnowledgeDocument:
        document_id = document.id
        async with document_lock(document_id):
            document = await self.get_document(session, document_id, include_deleted=True)
            document.is_delete = True
            document.status = "DELETED"
            document.error_code = "DOCUMENT_DELETE_PENDING"
            await session.execute(
                soft_delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
            )
            await session.commit()
            try:
                store = await asyncio.to_thread(
                    get_vector_store, document.embedding_profile or "legacy"
                )
                await store.delete_document(str(document_id))
                # A failed attempt can also have written into the current model's namespace.
                current = await asyncio.to_thread(get_vector_store, embedding_profile())
                if current is not store:
                    await current.delete_document(str(document_id))
                await session.execute(
                    soft_delete(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
                )
                document.error_code = None
                await session.commit()
            except Exception as exc:
                await session.rollback()
                failed = await get_history(session, KnowledgeDocument, document_id)
                if failed is not None:
                    failed.error_code = "DOCUMENT_DELETE_INCOMPLETE"
                    await session.commit()
                raise AppError(503, "TOOL_UNAVAILABLE", "文档已隐藏，但索引清理尚未完成") from exc
            return await self.get_document(session, document_id, include_deleted=True)

    async def search(
        self,
        session: AsyncSession,
        collection_id: uuid.UUID | list[uuid.UUID],
        query: str,
        top_k: int,
    ) -> SearchResponse:
        # Query and documents must use the same provider/dimensions. Chroma proposes candidates;
        # PostgreSQL then filters out stale/deleted chunks before citations are returned.
        provider = get_embedding_provider()
        identifiers = collection_id if isinstance(collection_id, list) else [collection_id]
        if not identifiers:
            result = _empty_search(provider.source)
            result.answer = "本次未选择知识库，未执行知识库检索。"
            return result
        embedding = await provider.embed_query(query)
        store = await asyncio.to_thread(get_vector_store, embedding_profile())
        candidates = await store.query(
            str(identifiers[0]) if len(identifiers) == 1 else list(map(str, identifiers)),
            embedding,
            max(top_k * 3, top_k),
        )
        vector_ids = [candidate["vector_id"] for candidate in candidates]
        if not vector_ids:
            return _empty_search(provider.source)

        rows = list(
            (
                await session.scalars(
                    select(KnowledgeChunk)
                    .join(KnowledgeDocument)
                    .where(
                        KnowledgeChunk.vector_id.in_(vector_ids),
                        KnowledgeDocument.collection_id.in_(identifiers),
                        KnowledgeDocument.status == "READY",
                    )
                    .options(selectinload(KnowledgeChunk.document))
                )
            ).all()
        )
        chunks_by_vector = {chunk.vector_id: chunk for chunk in rows}
        hits: list[SearchHit] = []
        matching_chunks = []
        # The lexical-overlap guard makes the deterministic Mock embedding conservative: a vector
        # collision alone cannot become "evidence" for an unrelated question.
        query_terms = set(tokenize(query))
        for candidate in candidates:
            chunk = chunks_by_vector.get(candidate["vector_id"])
            score = round(candidate["score"], 4)
            chunk_terms = set(tokenize(chunk.content)) if chunk is not None else set()
            if (
                chunk is None
                or score < settings.rag_min_score
                or (provider.source == "MOCK" and not query_terms.intersection(chunk_terms))
            ):
                continue
            matching_chunks.append((chunk, score))
        if company_answer := await supplier_response(
            session, query, matching_chunks, top_k, provider.source
        ):
            return company_answer
        for chunk, score in matching_chunks[:top_k]:
            hits.append(
                SearchHit(
                    document_id=chunk.document_id,
                    collection_id=chunk.document.collection_id,
                    filename=chunk.document.filename,
                    chunk_id=chunk.id,
                    page_number=chunk.page_number,
                    snippet=_snippet(chunk.content),
                    score=score,
                )
            )
        if not hits:
            return _empty_search(provider.source)
        first = hits[0]
        location = f"第 {first.page_number} 页" if first.page_number else ""
        answer = f"根据《{first.filename}》{location}：{first.snippet}"
        return SearchResponse(
            hits=hits,
            answer=answer,
            source=provider.source,
            has_sufficient_evidence=True,
        )

    async def get_document(
        self, session: AsyncSession, document_id: uuid.UUID, *, include_deleted: bool = False
    ) -> KnowledgeDocument:
        document = await session.scalar(
            select(KnowledgeDocument)
            .where(KnowledgeDocument.id == document_id)
            .execution_options(populate_existing=True, include_deleted=include_deleted)
            .options(
                selectinload(KnowledgeDocument.uploader),
                selectinload(KnowledgeDocument.chunks),
            )
        )
        if document is None:
            raise AppError(404, "NOT_FOUND", "文档不存在")
        return document


def _snippet(content: str, limit: int = 360) -> str:
    return content if len(content) <= limit else f"{content[:limit].rstrip()}…"


def _empty_search(source: str) -> SearchResponse:
    return SearchResponse(
        hits=[],
        answer="当前知识库未检索到足够依据。",
        source=source,
        has_sufficient_evidence=False,
    )


def _error_code(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.code
    if isinstance(exc, OSError):
        return "DOCUMENT_STORAGE_ERROR"
    return "DOCUMENT_INDEX_FAILED"


knowledge_service = KnowledgeService()
