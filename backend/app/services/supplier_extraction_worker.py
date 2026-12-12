import asyncio
import logging

from sqlalchemy import exists, select, text

from app.db.session import SessionFactory, engine
from app.models.knowledge import KnowledgeCollection, KnowledgeDocument
from app.models.supplier_dossier import SupplierExtraction
from app.services.supplier_dossier import enqueue_extraction, process_extraction

logger = logging.getLogger(__name__)


class SupplierExtractionWorker:
    def __init__(self):
        self.task = None

    def start(self):
        if not self.task:
            self.task = asyncio.create_task(self._run())

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    async def _run(self):
        while True:
            try:
                if not await self.run_once():
                    await asyncio.sleep(2)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("supplier.extraction_worker_failed")
                await asyncio.sleep(3)

    async def run_once(self):
        async with SessionFactory() as session:
            # Also cover documents uploaded before this feature, with one job per source version.
            documents = list(
                (
                    await session.scalars(
                        select(KnowledgeDocument)
                        .join(KnowledgeCollection)
                        .where(
                            KnowledgeDocument.status == "READY",
                            KnowledgeCollection.deleted_at.is_(None),
                            ~exists().where(
                                SupplierExtraction.document_id == KnowledgeDocument.id,
                                SupplierExtraction.source_index_version
                                == KnowledgeDocument.index_version,
                            ),
                        )
                        .order_by(KnowledgeDocument.created_at)
                        .limit(8)
                    )
                ).all()
            )
            for document in documents:
                await enqueue_extraction(session, document)
            await session.commit()
            ids = list(
                (
                    await session.scalars(
                        select(SupplierExtraction.id)
                        .where(SupplierExtraction.status.in_(["PENDING", "RUNNING"]))
                        .order_by(SupplierExtraction.created_at)
                        .limit(16)
                    )
                ).all()
            )
        for identifier in ids:
            key = (identifier.int & ((1 << 62) - 1)) | (1 << 62)
            async with engine.connect() as connection:
                acquired = await connection.scalar(
                    text("SELECT pg_try_advisory_lock(:key)"), {"key": key}
                )
                await connection.commit()
                if not acquired:
                    continue
                try:
                    await process_extraction(identifier, SessionFactory)
                finally:
                    await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                    await connection.commit()
                return True
        return False


supplier_extraction_worker = SupplierExtractionWorker()
