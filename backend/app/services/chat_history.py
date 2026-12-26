"""Per-owner history order and logical deletion, independent of business records."""

from datetime import UTC, datetime

from sqlalchemy import case, select, update

from app.core.errors import AppError
from app.db.soft_delete import soft_delete
from app.models.approval import AuditEvent
from app.models.chat import ChatMessage, ChatSession
from app.models.identity import User


async def lock_history(session, user_id):
    # Lock even an empty history. Creation, moving, archiving and deletion share this lock.
    await session.scalar(select(User.id).where(User.id == user_id).with_for_update())


async def selected_sessions(session, user_id, identifiers):
    rows = list(
        (
            await session.scalars(
                select(ChatSession)
                .where(
                    ChatSession.id.in_(identifiers),
                )
                .with_for_update()
                .execution_options(populate_existing=True, include_deleted=True)
            )
        ).all()
    )
    if any(row.owner_id != user_id for row in rows):
        raise AppError(403, "FORBIDDEN", "只能管理自己的会话记录")
    if len(rows) != len(identifiers):
        raise AppError(404, "NOT_FOUND", "所选会话不存在，请刷新列表")
    return rows


async def move_history(session, user_id, body):
    await lock_history(session, user_id)
    selected = await selected_sessions(session, user_id, body.session_ids)
    if any(row.deleted_at or row.archived_at for row in selected):
        raise AppError(409, "STATE_CONFLICT", "所选会话已删除或归档，请刷新列表")
    rows = list(
        (
            await session.scalars(
                select(ChatSession)
                .where(
                    ChatSession.owner_id == user_id,
                    ChatSession.deleted_at.is_(None),
                    ChatSession.archived_at.is_(None),
                )
                .order_by(ChatSession.sort_position, ChatSession.id)
            )
        ).all()
    )
    chosen = set(body.session_ids)
    if body.action == "UP":
        for index in range(1, len(rows)):
            if rows[index].id in chosen and rows[index - 1].id not in chosen:
                rows[index - 1], rows[index] = rows[index], rows[index - 1]
    elif body.action == "DOWN":
        for index in range(len(rows) - 2, -1, -1):
            if rows[index].id in chosen and rows[index + 1].id not in chosen:
                rows[index], rows[index + 1] = rows[index + 1], rows[index]
    else:
        selected_rows = [row for row in rows if row.id in chosen]
        remaining = [row for row in rows if row.id not in chosen]
        rows = selected_rows + remaining if body.action == "TOP" else remaining + selected_rows
    positions = {row.id: index for index, row in enumerate(rows) if row.sort_position != index}
    if positions:
        await session.execute(
            update(ChatSession)
            .where(ChatSession.id.in_(positions))
            .values(
                sort_position=case(positions, value=ChatSession.id),
                updated_at=ChatSession.updated_at,
            )
        )
    await session.commit()
    # Refresh all fields while retaining the order just computed.
    return list(
        (
            await session.scalars(
                select(ChatSession)
                .where(
                    ChatSession.owner_id == user_id,
                    ChatSession.deleted_at.is_(None),
                    ChatSession.archived_at.is_(None),
                )
                .order_by(ChatSession.sort_position, ChatSession.id)
                .execution_options(populate_existing=True, include_deleted=True)
            )
        ).all()
    )


async def delete_history(session, user_id, identifiers, request_id):
    await lock_history(session, user_id)
    rows = await selected_sessions(session, user_id, identifiers)
    now = datetime.now(UTC)
    for row in rows:
        if row.deleted_at is None:
            row.is_delete = True
            row.deleted_at = now
            await session.execute(soft_delete(ChatMessage).where(ChatMessage.session_id == row.id))
            session.add(
                AuditEvent(
                    actor_id=user_id,
                    action="chat.session_deleted",
                    resource_type="chat_session",
                    resource_id=row.id,
                    request_id=request_id,
                    after_json={"deleted_at": now.isoformat()},
                )
            )
    await session.commit()
    return identifiers
