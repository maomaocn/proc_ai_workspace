"""Bounded background consumers of the PostgreSQL document queue.

PENDING/INDEXING rows are the durable queue. Advisory locks allow safe recovery after crashes
and safe operation across multiple API processes, without sharing AsyncSession instances.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select

from app.core.config import settings
from app.core.errors import AppError
from app.db.session import SessionFactory
from app.db.soft_delete import get_history
from app.models.knowledge import KnowledgeDocument
from app.rag.service import knowledge_service

logger = logging.getLogger(__name__)


class KnowledgeIndexer:
    def __init__(self) -> None:
        self.tasks: list[asyncio.Task] = []

    def start(self) -> None:
        if not self.tasks:
            self.tasks = [
                asyncio.create_task(self._run()) for _ in range(settings.knowledge_index_workers)
            ]

    async def close(self) -> None:
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        self.tasks = []

    async def _run(self) -> None:
        while True:
            try:
                if not await self.run_once():
                    await asyncio.sleep(1)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("knowledge.worker_failed")
                await asyncio.sleep(2)

    async def run_once(self) -> bool:
        async with SessionFactory() as session:
            ids = list(
                (
                    await session.scalars(
                        select(KnowledgeDocument.id)
                        .where(
                            or_(
                                KnowledgeDocument.status.in_(["PENDING", "INDEXING"]),
                                and_(
                                    KnowledgeDocument.status == "DELETED",
                                    or_(
                                        KnowledgeDocument.error_code == "DOCUMENT_DELETE_PENDING",
                                        and_(
                                            KnowledgeDocument.error_code
                                            == "DOCUMENT_DELETE_INCOMPLETE",
                                            KnowledgeDocument.updated_at
                                            < datetime.now(UTC) - timedelta(seconds=30),
                                        ),
                                    ),
                                ),
                            )
                        )
                        .order_by(KnowledgeDocument.updated_at)
                        .limit(16)
                        .execution_options(include_deleted=True)
                    )
                ).all()
            )
        for document_id in ids:
            async with SessionFactory() as session:
                try:
                    document = await get_history(session, KnowledgeDocument, document_id)
                    if document is None:
                        continue
                    if document.status == "DELETED":
                        await knowledge_service.delete_document(session, document)
                    else:
                        await knowledge_service.index_document(session, document_id)
                    return True
                except AppError as exc:
                    if exc.code == "DOCUMENT_BUSY":
                        continue
                    logger.warning(
                        "knowledge.index_failed",
                        extra={
                            "event_data": {
                                "document_id": str(document_id),
                                "error_code": exc.code,
                            }
                        },
                    )
                    return True
        return False


knowledge_indexer = KnowledgeIndexer()
