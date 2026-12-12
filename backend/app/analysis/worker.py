import asyncio
import hashlib
import logging

from sqlalchemy import func, or_, select, text

from app.analysis.runtime import analysis_runtime
from app.db.session import SessionFactory, engine
from app.models.analysis import ProcurementAnalysis

logger = logging.getLogger(__name__)


class AnalysisWorker:
    def __init__(self):
        self.task = None

    def start(self):
        if self.task is None:
            self.task = asyncio.create_task(self.run())

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        await analysis_runtime.close()

    async def run_once(self):
        async with SessionFactory() as session:
            ids = list(
                (
                    await session.scalars(
                        select(ProcurementAnalysis.id)
                        .where(
                            ProcurementAnalysis.status.in_(["PENDING", "RUNNING"]),
                            or_(
                                ProcurementAnalysis.retry_at.is_(None),
                                ProcurementAnalysis.retry_at <= func.now(),
                            ),
                        )
                        .order_by(ProcurementAnalysis.created_at)
                        .limit(8)
                    )
                ).all()
            )
        for identifier in ids:
            key = int.from_bytes(
                hashlib.sha256(f"analysis:{identifier}".encode()).digest()[:8], "big", signed=True
            )
            async with engine.connect() as connection:
                acquired = await connection.scalar(
                    text("SELECT pg_try_advisory_lock(:key)"), {"key": key}
                )
                await connection.commit()
                if not acquired:
                    continue
                try:
                    await analysis_runtime.process(identifier)
                    return True
                finally:
                    await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
                    await connection.commit()
        return False

    async def run(self):
        while True:
            try:
                if not await self.run_once():
                    await asyncio.sleep(1)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "analysis.worker_failed",
                    extra={"event_data": {"error_type": type(exc).__name__}},
                )
                await asyncio.sleep(2)


analysis_worker = AnalysisWorker()
