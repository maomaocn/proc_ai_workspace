import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import or_, select

from app.api.deps import DatabaseSession, require_permission
from app.core.errors import AppError
from app.db.soft_delete import soft_delete
from app.models.account_security import PasswordResetRequest
from app.models.identity import User
from app.schemas.auth import (
    CategoryManagementGrant,
    PasswordResetDecision,
    PasswordResetIssued,
    PasswordResetRead,
    UserCreate,
    UserRead,
)
from app.schemas.common import Page
from app.services.account_security import decide_recovery, find_user, security_audit

router = APIRouter(prefix="/admin", tags=["Administration"])
AdminUser = Annotated[User, Depends(require_permission("user:list"))]
Creator = Annotated[User, Depends(require_permission("user:create"))]
RecoveryAdmin = Annotated[User, Depends(require_permission("user:reset_password"))]
GrantAdmin = Annotated[User, Depends(require_permission("user:assign_permission"))]


@router.get("/users", response_model=Page[UserRead])
async def list_users(
    _: AdminUser,
    session: DatabaseSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[UserRead]:
    from app.api.v1.access import users as managed_users

    return await managed_users(
        _, session, q="", active=None, account_type=None, page=page, page_size=page_size
    )


@router.post("/users", response_model=UserRead, status_code=201)
async def create_user(
    body: UserCreate,
    actor: Creator,
    session: DatabaseSession,
    request: Request,
) -> UserRead:
    # Compatibility endpoint cannot introduce administrative identities or bypass scoped grants.
    if body.roles != {"EMPLOYEE"}:
        raise AppError(403, "FORBIDDEN", "管理身份与业务授权请使用独立管理接口，不能随创建账号分配")
    from app.api.v1.access import create_user as managed_create
    from app.schemas.access import UserCreate as ManagedCreate

    result = await managed_create(
        ManagedCreate(
            username=body.username,
            password=body.password,
            confirm_password=body.password,
            department_id=body.department_id,
            confirmed=True,
        ),
        actor,
        session,
        request,
    )
    return UserRead.model_validate(result)


@router.get("/password-reset-requests", response_model=list[PasswordResetRead])
async def list_password_recoveries(_: RecoveryAdmin, session: DatabaseSession, response: Response):
    from app.services.access import ensure_permission

    ensure_permission(_, "user:reset_password")
    response.headers["Cache-Control"] = "no-store"
    scope = select(User.id).where(
        or_(User.account_type == "employee", User.id == _.id), User.deleted_at.is_(None)
    )
    if _.account_type == "super_admin":
        scope = select(User.id).where(User.account_type != "super_admin", User.deleted_at.is_(None))
    return list(
        (
            await session.scalars(
                select(PasswordResetRequest)
                .where(
                    PasswordResetRequest.user_id.in_(scope),
                )
                .order_by(PasswordResetRequest.created_at.desc())
                .limit(100)
            )
        ).all()
    )


@router.post("/password-reset-requests/{identifier}/decision", response_model=PasswordResetIssued)
async def review_password_recovery(
    identifier: uuid.UUID,
    body: PasswordResetDecision,
    actor: RecoveryAdmin,
    session: DatabaseSession,
    request: Request,
    response: Response,
):
    from app.services.access import ensure_permission

    ensure_permission(actor, "user:reset_password")
    response.headers["Cache-Control"] = "no-store"
    return await decide_recovery(session, identifier, actor, body, request.state.request_id)


@router.patch("/users/{user_id}/category-permission", response_model=UserRead)
async def grant_category_management(
    user_id: uuid.UUID,
    body: CategoryManagementGrant,
    actor: GrantAdmin,
    session: DatabaseSession,
    request: Request,
):
    from sqlalchemy import text

    from app.api.v1.access import check_grants, target_user
    from app.models.rbac import Permission, UserPermission
    from app.services.access import ensure_permission

    await session.execute(text("SELECT pg_advisory_xact_lock(7318240017)"))
    from app.services.access import load_access

    await load_access(session, actor)
    ensure_permission(actor, "user:assign_permission")
    user = await target_user(session, actor, user_id)
    permission = await session.scalar(
        select(Permission).where(Permission.code == "knowledge:category:manage")
    )
    await check_grants(session, actor, user, set(), {permission.id})
    if body.allowed:
        if not await session.scalar(
            select(UserPermission.id).where(
                UserPermission.user_id == user_id,
                UserPermission.permission_id == permission.id,
                UserPermission.grantor_id == actor.id,
            )
        ):
            session.add(
                UserPermission(user_id=user_id, permission_id=permission.id, grantor_id=actor.id)
            )
    else:
        await session.execute(
            soft_delete(UserPermission).where(
                UserPermission.user_id == user_id,
                UserPermission.permission_id == permission.id,
                UserPermission.grantor_id == actor.id,
            )
        )
    user.can_manage_knowledge_categories = body.allowed
    user.version += 1
    security_audit(
        session,
        actor.id,
        "knowledge.category_permission_changed",
        user.id,
        request.state.request_id,
        {"allowed": body.allowed},
    )
    await session.commit()
    return UserRead.model_validate(await find_user(session, user.username))
