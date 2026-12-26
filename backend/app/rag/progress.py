"""Read-only SSE snapshots of committed ingestion progress, with short DB sessions."""

import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.errors import AppError
from app.db.session import SessionFactory
from app.models.identity import User
from app.models.knowledge import KnowledgeDocument
from app.rag.embedding import embedding_profile
from app.rag.permissions import require_collection_permission

FIELDS = (
    "id",
    "status",
    "index_version",
    "index_stage",
    "index_progress",
    "index_stats",
    "error_code",
    "embedding_profile",
    "updated_at",
)


async def read_progress(
    collection_id: uuid.UUID,
    user_id: uuid.UUID,
    document_id: uuid.UUID | None,
    auth_version: int | None = None,
) -> list[dict]:
    # Never hold a transaction or pool connection for the lifetime of the SSE connection.
    async with SessionFactory() as session:
        user = await session.scalar(
            select(User).where(User.id == user_id).options(selectinload(User.role_assignments))
        )
        if (
            user is None
            or not user.is_active
            or (auth_version is not None and user.auth_version != auth_version)
        ):
            raise AppError(401, "UNAUTHORIZED", "登录状态已失效")
        from app.services.access import load_access

        await load_access(session, user)
        await require_collection_permission(session, user, collection_id, "READ")
        query = select(*(getattr(KnowledgeDocument, field) for field in FIELDS)).where(
            KnowledgeDocument.collection_id == collection_id
        )
        if document_id is not None:
            query = query.where(KnowledgeDocument.id == document_id)
        else:
            query = query.where(KnowledgeDocument.status != "DELETED")
        rows = (
            (await session.execute(query.order_by(KnowledgeDocument.created_at.desc()).limit(100)))
            .mappings()
            .all()
        )
        profile = embedding_profile()
        return [
            {
                **row,
                "requires_reindex": row["status"] == "READY"
                and row["embedding_profile"] != profile,
            }
            for row in rows
        ]


async def progress_events(
    collection_id: uuid.UUID,
    user_id: uuid.UUID,
    document_id: uuid.UUID | None = None,
    *,
    poll_seconds: float = 0.4,
    heartbeat_seconds: float = 10,
    lifetime_seconds: float = 55,
    auth_version: int | None = None,
) -> AsyncIterator[str]:
    """Reconnect always starts with the latest snapshot, not a history replay.

    The bounded lifetime revalidates JWT on the next connection. ACL and account status are
    checked on every read. Closing this generator never cancels the durable indexing job.
    """
    previous = ""
    started = time.monotonic()
    last_sent = started
    while time.monotonic() - started < lifetime_seconds:
        try:
            documents = (
                await read_progress(collection_id, user_id, document_id, auth_version)
                if auth_version is not None
                else await read_progress(collection_id, user_id, document_id)
            )
        except AppError as exc:
            payload = json.dumps({"code": exc.code, "message": exc.message}, ensure_ascii=False)
            yield f"event: access_denied\ndata: {payload}\n\n"
            return
        payload = json.dumps(
            {"collection_id": str(collection_id), "documents": documents},
            ensure_ascii=False,
            default=str,
            sort_keys=True,
        )
        revision = hashlib.sha256(payload.encode()).hexdigest()[:24]
        if revision != previous:
            yield f"id: {revision}\nevent: progress\ndata: {payload}\n\n"
            previous = revision
            last_sent = time.monotonic()
        elif time.monotonic() - last_sent >= heartbeat_seconds:
            yield ": keep-alive\n\n"
            last_sent = time.monotonic()
        if not any(doc["status"] in {"PENDING", "INDEXING"} for doc in documents):
            return
        await asyncio.sleep(poll_seconds)
