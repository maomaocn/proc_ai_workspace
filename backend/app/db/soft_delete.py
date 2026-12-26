"""Shared tombstone semantics. Request parameters can never disable the live-row scope."""

from datetime import UTC, datetime

from sqlalchemy import event, func, inspect, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, with_loader_criteria

from app.db.base import Base


def soft_delete(model):
    table = getattr(model, "__table__", model)
    values = {"is_delete": True}
    if "deleted_at" in table.c:
        values["deleted_at"] = func.now()
    if table.name == "knowledge_documents":
        values.update(status="DELETED", error_code="DOCUMENT_DELETE_PENDING")
    if table.name == "users":
        values.update(is_active=False, auth_version=table.c.auth_version + 1)
    return update(model).where(table.c.is_delete.is_(False)).values(**values)


async def get_live(session, model, identifier, **options):
    options.setdefault("populate_existing", True)
    row = await session.get(model, identifier, **options)
    return None if row is not None and row.is_delete else row


async def get_history(session, model, identifier):
    """Server-only metadata lookup; never use for access checks or business mutation."""
    return await session.get(
        model, identifier, populate_existing=True, execution_options={"include_deleted": True}
    )


async def save_links(session, objects):
    """Composite relations retain their row when an explicitly removed link is re-granted."""
    for obj in objects:
        mapper = inspect(type(obj))
        if len(mapper.primary_key) > 1:
            identity = tuple(getattr(obj, column.key) for column in mapper.primary_key)
            existing = await session.get(
                type(obj),
                identity,
                populate_existing=True,
                execution_options={"include_deleted": True},
                with_for_update=True,
            )
            if existing is not None:
                if existing.is_delete:
                    for key, value in inspect(obj).dict.items():
                        if not key.startswith("_") and key != "is_delete":
                            setattr(existing, key, value)
                    existing.is_delete = False
                continue
        session.add(obj)


@event.listens_for(Session, "do_orm_execute")
def live_rows(state):
    if state.is_delete:
        model = state.bind_arguments.get("mapper")
        table = state.statement.table
        if "is_delete" in table.c:
            target = model.class_ if model else table
            state.statement = soft_delete(target).where(*state.statement._where_criteria)
        return
    if state.execution_options.get("include_deleted") or state.is_column_load:
        return
    if state.is_select or state.is_update:
        # Historical display names remain readable; this never bypasses an actor lookup.
        path = getattr(state.loader_strategy_path, "path", ())
        if state.is_relationship_load and any(
            getattr(part, "info", {}).get("historical_metadata") for part in path
        ):
            return
        state.statement = state.statement.options(
            with_loader_criteria(
                Base,
                lambda model: model.is_delete.is_(False),
                include_aliases=True,
                propagate_to_loaders=False,
            )
        )


@event.listens_for(Session, "before_flush")
def keep_deleted_rows(session, *_):
    for obj in set(session.new) | set(session.dirty):
        if isinstance(obj, Base):
            legacy_deleted = getattr(obj, "deleted_at", None) is not None
            document_deleted = (
                obj.__tablename__ == "knowledge_documents"
                and getattr(obj, "status", None) == "DELETED"
            )
            if legacy_deleted or document_deleted:
                obj.is_delete = True
            if (
                obj.is_delete
                and obj.__tablename__ == "knowledge_documents"
                and obj.status != "DELETED"
            ):
                obj.status = "DELETED"
                obj.error_code = "DOCUMENT_DELETE_PENDING"
            if obj.is_delete and hasattr(obj, "deleted_at") and obj.deleted_at is None:
                obj.deleted_at = datetime.now(UTC)
    for obj in list(session.deleted):
        if isinstance(obj, Base):
            session.add(obj)
            obj.is_delete = True
            if hasattr(obj, "deleted_at"):
                obj.deleted_at = datetime.now(UTC)
            if obj.__tablename__ == "users":
                obj.is_active = False
                obj.auth_version += 1
            if obj.__tablename__ == "knowledge_documents":
                obj.status = "DELETED"
                obj.error_code = "DOCUMENT_DELETE_PENDING"


@event.listens_for(Engine, "before_cursor_execute")
def prevent_physical_deletes(connection, cursor, statement, parameters, context, executemany):
    compiled = getattr(context, "compiled", None)
    expression = getattr(compiled, "statement", None)
    if getattr(expression, "is_delete", False):
        table = getattr(expression, "table", None)
        if table is not None and "is_delete" in table.c:
            raise RuntimeError(
                "Physical deletion of application records is forbidden; use is_delete"
            )
