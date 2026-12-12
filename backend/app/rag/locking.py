import hashlib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.core.errors import AppError
from app.db.session import engine


@asynccontextmanager
async def document_lock(document_id: uuid.UUID) -> AsyncIterator[AsyncConnection]:
    """Cross-process exclusion; PostgreSQL releases it even if the API process crashes.

    Pin the physical connection until unlock, since sessions used for progress commit repeatedly.
    Indexing, delete and reindex all use the same lock.
    """
    key = int.from_bytes(document_id.bytes[:8], "big", signed=True)
    async with engine.connect() as connection:
        acquired = await connection.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})
        await connection.commit()
        if not acquired:
            raise AppError(409, "DOCUMENT_BUSY", "文档正在处理中，请等待完成后重试")
        try:
            yield connection
        finally:
            await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
            await connection.commit()


@asynccontextmanager
async def pdf_text_lock(
    connection: AsyncConnection, collection_id: uuid.UUID, digest: str
) -> AsyncIterator[None]:
    # Keep the fingerprint locked through publication, even when progress commits.
    lock_hash = hashlib.sha256(f"pdf-text:{collection_id}:{digest}".encode()).digest()
    key = int.from_bytes(lock_hash[:8], "big", signed=True)
    try:
        await connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
        await connection.commit()
        yield
    finally:
        if connection.in_transaction():
            await connection.rollback()
        if not connection.invalidated:
            await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
            await connection.commit()
