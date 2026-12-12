"""Administration with identity, delegated scope, provenance and transactional guards."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.api.deps import CurrentUser, DatabaseSession
from app.core.config import settings
from app.core.errors import AppError
from app.core.rbac_catalog import COMPONENTS, PERMISSIONS, SPECIAL, SUPER_ONLY
from app.core.security import hash_password, verify_password_or_dummy
from app.db.soft_delete import get_live, save_links, soft_delete
from app.models.approval import AuditEvent, IdempotencyRecord
from app.models.identity import Department, User, UserRole
from app.models.rbac import (
    AdminGrantablePermission,
    AdminGrantableRole,
    AdminManageableGroup,
    GroupMember,
    GroupPermission,
    GroupRole,
    Menu,
    MenuPermission,
    Permission,
    Role,
    RolePermission,
    UserGroup,
    UserPermission,
)
from app.schemas import access as schema
from app.schemas.auth import UserRead
from app.services.access import ensure_permission, load_access, visible_menus

router = APIRouter(prefix="/access", tags=["Access management"])


def require_super(actor):
    if actor.account_type != "super_admin":
        raise AppError(403, "FORBIDDEN", "仅超级管理员可以执行此操作")


def version(row, expected):
    if row.version != expected:
        raise AppError(
            409,
            "VERSION_CONFLICT",
            "数据已被其他操作更新，请重新加载后合并",
            {"version": row.version},
        )


def serial(row, fields):
    return {
        key: str(value) if isinstance(value, uuid.UUID) else value
        for key in fields
        if (value := getattr(row, key)) is not None
    }


class Mutation:
    def __init__(self, session, actor, request):
        self.db, self.actor, self.request = session, actor, request
        self.key = None
        self.cached = None

    async def start(self, permission, super_only=False):
        # Shared mutex serializes final authorization checks with revocation and protection changes.
        await self.db.execute(text("SELECT pg_advisory_xact_lock(7318240017)"))
        previous_auth_version = self.actor.auth_version
        await self.db.refresh(
            self.actor, ["is_active", "is_delete", "deleted_at", "account_type", "auth_version"]
        )
        if self.actor.auth_version != previous_auth_version:
            raise AppError(401, "UNAUTHORIZED", "凭据已变更，请重新登录")
        await load_access(self.db, self.actor)
        if not self.actor.is_active or self.actor.is_delete or self.actor.deleted_at:
            raise AppError(401, "UNAUTHORIZED", "账号已停用")
        ensure_permission(self.actor, permission)
        if super_only:
            require_super(self.actor)
        raw = self.request.headers.get("Idempotency-Key")
        if raw:
            try:
                self.key = uuid.UUID(raw)
            except ValueError as exc:
                raise AppError(400, "VALIDATION_ERROR", "幂等键必须是 UUID") from exc
            self.operation = (
                "access:"
                + hashlib.sha256(
                    (self.request.method + self.request.url.path).encode()
                ).hexdigest()[:50]
            )
            body = await self.request.json()
            canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            self.digest = hmac.new(
                settings.jwt_secret_key.encode(), canonical.encode(), hashlib.sha256
            ).hexdigest()
            row = await self.db.scalar(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.actor_id == self.actor.id,
                    IdempotencyRecord.operation == self.operation,
                    IdempotencyRecord.idempotency_key == self.key,
                )
            )
            if row:
                if row.request_hash != self.digest:
                    raise AppError(409, "IDEMPOTENCY_CONFLICT", "同一幂等键不能用于不同内容")
                self.cached = row.response_json
        return self

    async def finish(self, row, action, result, before=None):
        result.setdefault("is_delete", bool(row.is_delete))
        self.db.add(
            AuditEvent(
                actor_id=self.actor.id,
                action=action,
                resource_type=row.__tablename__,
                resource_id=row.id,
                request_id=self.request.state.request_id,
                before_json=before,
                after_json=result,
            )
        )
        if self.key:
            self.db.add(
                IdempotencyRecord(
                    actor_id=self.actor.id,
                    operation=self.operation,
                    idempotency_key=self.key,
                    request_hash=self.digest,
                    resource_type=row.__tablename__,
                    resource_id=row.id,
                    response_json=result,
                )
            )
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise AppError(409, "STATE_CONFLICT", "编码、名称或关联已存在，或对象仍被引用") from exc
        return result


async def target_user(db, actor, identifier):
    user = await db.scalar(
        select(User)
        .where(User.id == identifier, User.deleted_at.is_(None))
        .options(selectinload(User.department), selectinload(User.role_assignments))
    )
    if not user or (
        actor.account_type != "super_admin"
        and (user.account_type != "employee" or user.id == actor.id)
    ):
        raise AppError(404, "NOT_FOUND", "目标用户不存在或不在管理范围内")
    return user


async def row_or_404(db, cls, identifier):
    row = await get_live(db, cls, identifier)
    if row is None or getattr(row, "is_delete", False) or getattr(row, "deleted_at", None):
        raise AppError(404, "NOT_FOUND", "对象不存在")
    return row


async def catalog_permissions(db, ids):
    rows = list((await db.scalars(select(Permission).where(Permission.id.in_(ids)))).all())
    if len(rows) != len(ids):
        raise AppError(400, "VALIDATION_ERROR", "包含不存在的权限")
    return rows


async def role_permission_codes(db, ids):
    return set(
        (
            await db.scalars(
                select(Permission.code).join(RolePermission).where(RolePermission.role_id.in_(ids))
            )
        ).all()
    )


async def grantable_roles(db, ids, allow_protected=False):
    rows = list(
        (await db.scalars(select(Role).where(Role.id.in_(ids), Role.active.is_(True)))).all()
    )
    if len(rows) != len(ids) or any(
        row.code in {"SUPER_ADMIN", "ADMIN", "admin_base"} for row in rows
    ):
        raise AppError(400, "VALIDATION_ERROR", "包含停用角色或受保护的管理身份角色")
    return rows


async def delegation(db, identifier):
    return dict(
        role_ids=[
            str(i)
            for i in (
                await db.scalars(
                    select(AdminGrantableRole.role_id).where(
                        AdminGrantableRole.admin_id == identifier
                    )
                )
            ).all()
        ],
        permission_ids=[
            str(i)
            for i in (
                await db.scalars(
                    select(AdminGrantablePermission.permission_id).where(
                        AdminGrantablePermission.admin_id == identifier
                    )
                )
            ).all()
        ],
        group_ids=[
            str(i)
            for i in (
                await db.scalars(
                    select(AdminManageableGroup.group_id).where(
                        AdminManageableGroup.admin_id == identifier
                    )
                )
            ).all()
        ],
    )


async def check_grants(db, actor, target, role_ids, permission_ids, allow_protected=False):
    roles = await grantable_roles(db, role_ids, allow_protected)
    permissions = await catalog_permissions(db, permission_ids)
    codes = await role_permission_codes(db, role_ids) | {p.code for p in permissions}
    if codes & (SUPER_ONLY | SPECIAL):
        raise AppError(403, "FORBIDDEN", "受保护权限不能通过普通授权分配")
    if target.account_type == "employee" and any(PERMISSIONS[c][2] for c in codes):
        raise AppError(403, "FORBIDDEN", "普通员工不能获得系统管理权限")
    if actor.account_type != "super_admin":
        scope = await delegation(db, actor.id)
        allowed_roles = set(scope["role_ids"])
        allowed_permissions = set(scope["permission_ids"])
        if (
            not {str(i) for i in role_ids} <= allowed_roles
            or not {str(i) for i in permission_ids} <= allowed_permissions
        ):
            raise AppError(403, "FORBIDDEN", "超出管理员可授予范围")
        role_codes = await role_permission_codes(db, role_ids)
        allowed_codes = set(
            (
                await db.scalars(
                    select(Permission.code).where(
                        Permission.id.in_([uuid.UUID(i) for i in allowed_permissions])
                    )
                )
            ).all()
        )
        if not role_codes <= allowed_codes:
            raise AppError(403, "FORBIDDEN", "角色内容超出当前可授予权限范围")
    return roles, permissions


@router.get("/me")
async def my_access(actor: CurrentUser, db: DatabaseSession):
    route_permissions = {}
    for menu in (await db.scalars(select(Menu).where(Menu.kind == "PAGE"))).all():
        codes = (
            await db.scalars(
                select(Permission.code)
                .join(MenuPermission)
                .where(MenuPermission.menu_id == menu.id)
            )
        ).all()
        route_permissions[menu.component_key] = sorted(
            set(codes) | set(COMPONENTS.get(menu.component_key, ("", "", []))[2])
        )
    return dict(
        route_permissions=route_permissions,
        user=UserRead.model_validate(actor).model_dump(mode="json"),
        permissions=actor.permissions,
        sources=actor._access_details,
        menus=await visible_menus(db, actor),
    )


@router.get("/permissions")
async def permissions(actor: CurrentUser, db: DatabaseSession):
    ensure_permission(actor, "permission:list")
    return [
        dict(
            **serial(row, ["id", "code", "name", "module", "is_system_management", "dependencies"]),
            assignable_to_group=row.code not in SUPER_ONLY | SPECIAL,
            assignable_to_role=row.code not in SUPER_ONLY | SPECIAL,
        )
        for row in (
            await db.scalars(select(Permission).order_by(Permission.module, Permission.code))
        ).all()
    ]


@router.get("/departments")
async def departments(actor: CurrentUser, db: DatabaseSession):
    if not {"user:create", "user:update"} & set(actor.permissions):
        raise AppError(403, "FORBIDDEN", "无权查看部门选项")
    return [
        serial(row, ["id", "name"])
        for row in (await db.scalars(select(Department).order_by(Department.name))).all()
    ]


@router.get("/users")
async def users(
    actor: CurrentUser,
    db: DatabaseSession,
    q: str = Query("", max_length=100),
    active: bool | None = None,
    account_type: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
):
    ensure_permission(actor, "user:list")
    filters = [User.deleted_at.is_(None)]
    if actor.account_type != "super_admin":
        filters.append(User.account_type == "employee")
    if account_type:
        if account_type not in {"employee", "admin", "super_admin"}:
            raise AppError(400, "VALIDATION_ERROR", "账号身份筛选无效")
        filters.append(User.account_type == account_type)
    if q:
        filters.append(or_(User.username.ilike("%" + q + "%"), User.nickname.ilike("%" + q + "%")))
    if active is not None:
        filters.append(User.is_active == active)
    total = await db.scalar(select(func.count()).select_from(User).where(*filters))
    rows = (
        await db.scalars(
            select(User)
            .where(*filters)
            .order_by(User.username)
            .options(selectinload(User.department), selectinload(User.role_assignments))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return dict(
        items=[
            UserRead.model_validate(await load_access(db, row)).model_dump(mode="json")
            for row in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/users", status_code=201)
async def create_user(
    body: schema.UserCreate, actor: CurrentUser, db: DatabaseSession, request: Request
):
    m = await Mutation(db, actor, request).start("user:create")
    if body.account_type == "admin":
        ensure_permission(actor, "user:create_admin")
        if not verify_password_or_dummy(body.operator_password or "", actor.password_hash):
            raise AppError(403, "FORBIDDEN", "操作人密码不正确")
    if m.cached:
        return m.cached
    if body.password != body.confirm_password:
        raise AppError(400, "VALIDATION_ERROR", "两次密码不一致")
    department = await row_or_404(db, Department, body.department_id)
    if await db.scalar(
        select(User.id)
        .where(func.lower(User.username) == body.username.lower())
        .execution_options(include_deleted=True)
    ):
        raise AppError(409, "STATE_CONFLICT", "用户名已存在，已删除账号的用户名也不释放")
    user = User(
        username=body.username.lower(),
        nickname=body.nickname,
        department=department,
        password_hash=hash_password(body.password),
        account_type=body.account_type,
        role_assignments=[],
    )
    db.add(user)
    await db.flush()
    if body.account_type == "admin":
        from app.services.role_groups import add_role_member

        await add_role_member(db, user.id, "admin_base", actor.id)
        await db.flush()
    result = UserRead.model_validate(await load_access(db, user)).model_dump(mode="json")
    return await m.finish(user, "access.user_created", result)


@router.get("/users/{identifier}")
async def user_detail(identifier: uuid.UUID, actor: CurrentUser, db: DatabaseSession):
    ensure_permission(actor, "user:list")
    return await user_detail_data(identifier, actor, db)


async def user_detail_data(identifier, actor, db):
    user = await target_user(db, actor, identifier)
    await load_access(db, user)
    roles = (
        await db.execute(
            select(GroupMember, UserGroup, Role)
            .join(UserGroup, UserGroup.id == GroupMember.group_id)
            .join(GroupRole, GroupRole.group_id == UserGroup.id)
            .join(Role, Role.id == GroupRole.role_id)
            .where(GroupMember.user_id == identifier)
        )
    ).all()
    grants = (
        await db.scalars(select(UserPermission).where(UserPermission.user_id == identifier))
    ).all()
    groups = (
        await db.execute(
            select(GroupMember, UserGroup)
            .join(UserGroup)
            .where(GroupMember.user_id == identifier, UserGroup.deleted_at.is_(None))
        )
    ).all()
    scope = await delegation(db, actor.id) if actor.account_type != "super_admin" else None
    editable_role_ids = set()
    if scope:
        allowed_permission_ids = {uuid.UUID(i) for i in scope["permission_ids"]}
        for role_id in scope["role_ids"]:
            current_ids = set(
                (
                    await db.scalars(
                        select(RolePermission.permission_id).where(
                            RolePermission.role_id == uuid.UUID(role_id)
                        )
                    )
                ).all()
            )
            if current_ids <= allowed_permission_ids:
                editable_role_ids.add(role_id)
    special_ids = set(
        (await db.scalars(select(Permission.id).where(Permission.code.in_(SPECIAL)))).all()
    )
    return dict(
        user=UserRead.model_validate(user).model_dump(mode="json"),
        sources=user._access_details,
        roles=[
            dict(
                id=str(member.id) + ":" + str(role.id),
                role_id=str(role.id),
                code=role.code,
                name=role.name,
                source="GROUP",
                group_id=str(group.id),
                group_name=group.name,
                grantor_id=str(member.added_by),
                editable=False,
            )
            for member, group, role in roles
        ],
        grants=[
            dict(
                id=str(g.id),
                permission_id=str(g.permission_id),
                grantor_id=str(g.grantor_id),
                editable=g.permission_id not in special_ids
                and (
                    actor.account_type == "super_admin"
                    or (
                        g.grantor_id == actor.id and str(g.permission_id) in scope["permission_ids"]
                    )
                ),
            )
            for g in grants
        ],
        groups=[
            dict(
                id=str(group.id),
                name=group.name,
                active=group.active,
                added_by=str(member.added_by),
            )
            for member, group in groups
        ],
    )


@router.get("/users/{identifier}/grant-options")
async def user_grant_options(identifier: uuid.UUID, actor: CurrentUser, db: DatabaseSession):
    ensure_permission(actor, "user:assign_role")
    ensure_permission(actor, "user:assign_permission")
    user = await target_user(db, actor, identifier)
    if user.id == actor.id or user.account_type == "super_admin":
        return dict(
            role_ids=[],
            permission_ids=[],
            can_edit=False,
            reason="不能修改本人或受保护超级管理员的授权",
        )
    scope = await delegation(db, actor.id) if actor.account_type != "super_admin" else None
    permission_rows = (await db.scalars(select(Permission))).all()
    allowed = [
        p
        for p in permission_rows
        if p.code not in SUPER_ONLY | SPECIAL
        and (user.account_type != "employee" or not p.is_system_management)
        and (scope is None or str(p.id) in scope["permission_ids"])
    ]
    allowed_codes = {p.code for p in allowed}
    role_ids = []
    for role in (await db.scalars(select(Role).where(Role.active.is_(True)))).all():
        if role.code in {"SUPER_ADMIN", "ADMIN", "admin_base"}:
            continue
        if scope is not None and str(role.id) not in scope["role_ids"]:
            continue
        if await role_permission_codes(db, {role.id}) <= allowed_codes:
            role_ids.append(str(role.id))
    can_edit = bool(role_ids or allowed)
    return dict(
        role_ids=sorted(role_ids),
        permission_ids=sorted(str(p.id) for p in allowed),
        can_edit=can_edit,
        reason=""
        if can_edit
        else (
            f"{actor.username} 尚无可授予范围。"
            "请由超级管理员在“管理员委派”中配置可分配角色和可授予权限；"
            "管理员身份不会自动授予转授权能力。"
        ),
    )


@router.patch("/users/{identifier}")
async def edit_user(
    identifier: uuid.UUID,
    body: schema.UserEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("user:update")
    user = await target_user(db, actor, identifier)
    if m.cached:
        return m.cached
    version(user, body.expected_version)
    if user.id == actor.id:
        raise AppError(403, "FORBIDDEN", "不能在管理界面修改本人账号状态")
    if user.account_type == "super_admin":
        raise AppError(403, "FORBIDDEN", "受保护超级管理员不能在网页停用或编辑")
    before = dict(
        is_active=user.is_active, nickname=user.nickname, department_id=str(user.department_id)
    )
    user.department = await row_or_404(db, Department, body.department_id)
    if user.is_active != body.is_active:
        user.auth_version += 1
    user.nickname = body.nickname
    user.is_active = body.is_active
    user.version += 1
    return await m.finish(
        user,
        "access.user_updated",
        dict(id=str(user.id), version=user.version, reason=body.reason, is_active=user.is_active),
        before,
    )


@router.delete("/users/{identifier}")
async def delete_user(
    identifier: uuid.UUID,
    body: schema.Change,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("user:delete")
    user = await target_user(db, actor, identifier)
    if m.cached:
        return m.cached
    version(user, body.expected_version)
    if user.id == actor.id or user.account_type == "super_admin":
        raise AppError(403, "FORBIDDEN", "不能删除本人或受保护超级管理员")
    before = await user_detail_data(identifier, actor, db)
    user.is_delete = True
    user.deleted_at = datetime.now(UTC)
    user.is_active = False
    user.auth_version += 1
    user.version += 1
    for cls, column in [
        (UserRole, UserRole.user_id),
        (UserPermission, UserPermission.user_id),
        (GroupMember, GroupMember.user_id),
        (AdminGrantableRole, AdminGrantableRole.admin_id),
        (AdminGrantablePermission, AdminGrantablePermission.admin_id),
        (AdminManageableGroup, AdminManageableGroup.admin_id),
    ]:
        await db.execute(soft_delete(cls).where(column == user.id))
    return await m.finish(
        user,
        "access.user_deleted",
        dict(id=str(user.id), version=user.version, reason=body.reason, deleted=True),
        before,
    )


@router.put("/users/{identifier}/grants")
async def edit_grants(
    identifier: uuid.UUID,
    body: schema.GrantEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("user:assign_role")
    ensure_permission(actor, "user:assign_permission")
    user = await target_user(db, actor, identifier)
    if m.cached:
        return m.cached
    version(user, body.expected_version)
    if user.id == actor.id or user.account_type == "super_admin":
        raise AppError(403, "FORBIDDEN", "不能修改本人或超管的授权")
    roles, permissions = await check_grants(
        db, actor, user, body.role_ids or set(), body.permission_ids
    )
    before = await user_detail_data(identifier, actor, db)
    permission_filter = [UserPermission.user_id == identifier]
    # The special capability is only writable through the dedicated delegation endpoint.
    special_ids = select(Permission.id).where(Permission.code.in_(SPECIAL))
    permission_filter.append(UserPermission.permission_id.not_in(special_ids))
    if actor.account_type != "super_admin":
        permission_filter.append(UserPermission.grantor_id == actor.id)
        # Out-of-scope historical grants remain untouched and read-only.
        editable_permission_ids = {
            uuid.UUID(g["permission_id"]) for g in before["grants"] if g["editable"]
        }
        permission_filter.append(UserPermission.permission_id.in_(editable_permission_ids))
    if body.role_ids:
        from app.services.role_groups import replace_legacy_roles

        allowed_roles = (
            None
            if actor.account_type == "super_admin"
            else set((await delegation(db, actor.id))["role_ids"])
        )
        await replace_legacy_roles(
            db,
            actor,
            user,
            roles,
            allowed_roles,
            None
            if actor.account_type == "super_admin"
            else set((await delegation(db, actor.id))["permission_ids"]),
        )
    await db.execute(soft_delete(UserPermission).where(*permission_filter))
    await save_links(
        db,
        [
            UserPermission(user_id=identifier, permission_id=p.id, grantor_id=actor.id)
            for p in permissions
        ],
    )
    user.version += 1
    await db.flush()
    await load_access(db, user)
    return await m.finish(
        user,
        "access.grants_changed",
        dict(
            id=str(user.id),
            version=user.version,
            role_ids=sorted(map(str, body.role_ids or [])),
            permission_ids=sorted(map(str, body.permission_ids)),
            reason=body.reason,
        ),
        before,
    )


@router.get("/delegations/{identifier}")
async def read_delegation(identifier: uuid.UUID, actor: CurrentUser, db: DatabaseSession):
    ensure_permission(actor, "delegation:view")
    require_super(actor)
    user = await row_or_404(db, User, identifier)
    if user.account_type != "admin":
        raise AppError(400, "VALIDATION_ERROR", "目标必须是管理员")
    await load_access(db, user)
    return dict(
        **(await delegation(db, identifier)),
        version=user.version,
        allow_create_admin="user:create_admin" in user.permissions,
    )


@router.put("/delegations/{identifier}")
async def edit_delegation(
    identifier: uuid.UUID,
    body: schema.DelegationEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("delegation:update", True)
    user = await row_or_404(db, User, identifier)
    if user.account_type != "admin" or not user.is_active:
        raise AppError(400, "VALIDATION_ERROR", "目标必须是启用的管理员")
    if not verify_password_or_dummy(body.operator_password, actor.password_hash):
        raise AppError(403, "FORBIDDEN", "操作人密码不正确")
    if m.cached:
        return m.cached
    version(user, body.expected_version)
    selected_roles = await grantable_roles(db, body.role_ids)
    permissions = await catalog_permissions(db, body.permission_ids)
    if any(p.is_system_management or p.code in SPECIAL for p in permissions):
        raise AppError(403, "FORBIDDEN", "可转授权范围仅允许业务权限")
    required = (
        await db.execute(
            select(RolePermission.role_id, Permission)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .where(RolePermission.role_id.in_(body.role_ids))
        )
    ).all()
    missing = {p.code: p for _, p in required if p.id not in body.permission_ids}
    if missing:
        codes = sorted(missing)
        role_names = "、".join(sorted(role.name for role in selected_roles))
        labels = "、".join(f"{missing[code].name}（{code}）" for code in codes)
        raise AppError(
            400,
            "VALIDATION_ERROR",
            f"可转授角色「{role_names}」缺少可授予权限：{labels}。"
            "请补齐所选角色权限，或取消不需要转授的角色。",
            {
                "missing_permissions": [
                    {"id": str(missing[c].id), "code": c, "name": missing[c].name} for c in codes
                ],
                "roles": [
                    {
                        "code": role.code,
                        "name": role.name,
                        "missing_permission_codes": sorted(
                            p.code for rid, p in required if rid == role.id and p.code in missing
                        ),
                    }
                    for role in sorted(selected_roles, key=lambda row: row.code)
                    if any(rid == role.id and p.code in missing for rid, p in required)
                ],
            },
        )
    for gid in body.group_ids:
        await row_or_404(db, UserGroup, gid)
    before = await read_delegation(identifier, actor, db)
    for cls in [AdminGrantableRole, AdminGrantablePermission, AdminManageableGroup]:
        await db.execute(soft_delete(cls).where(cls.admin_id == identifier))
    await save_links(
        db, [AdminGrantableRole(admin_id=identifier, role_id=i) for i in body.role_ids]
    )
    await save_links(
        db,
        [
            AdminGrantablePermission(admin_id=identifier, permission_id=i)
            for i in body.permission_ids
        ],
    )
    await save_links(
        db, [AdminManageableGroup(admin_id=identifier, group_id=i) for i in body.group_ids]
    )
    special_id = await db.scalar(
        select(Permission.id).where(Permission.code == "user:create_admin")
    )
    await db.execute(
        soft_delete(UserPermission).where(
            UserPermission.user_id == identifier, UserPermission.permission_id == special_id
        )
    )
    if body.allow_create_admin:
        db.add(UserPermission(user_id=identifier, permission_id=special_id, grantor_id=actor.id))
    user.version += 1
    return await m.finish(
        user,
        "access.delegation_changed",
        dict(
            id=str(identifier),
            version=user.version,
            role_ids=sorted(map(str, body.role_ids)),
            permission_ids=sorted(map(str, body.permission_ids)),
            group_ids=sorted(map(str, body.group_ids)),
            allow_create_admin=body.allow_create_admin,
            reason=body.reason,
        ),
        before,
    )


@router.put("/users/{identifier}/account-type")
async def edit_identity(
    identifier: uuid.UUID,
    body: schema.IdentityEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("account_type:update", True)
    user = await target_user(db, actor, identifier)
    if user.account_type == "super_admin" or user.id == actor.id:
        raise AppError(403, "FORBIDDEN", "不能更改受保护超级管理员身份")
    if not verify_password_or_dummy(body.operator_password, actor.password_hash):
        raise AppError(403, "FORBIDDEN", "操作人密码不正确")
    if m.cached:
        return m.cached
    version(user, body.expected_version)
    before = dict(account_type=user.account_type)
    if body.account_type != user.account_type:
        if body.account_type == "admin":
            from app.services.role_groups import add_role_member

            await add_role_member(db, identifier, "admin_base", actor.id)
        else:
            system_roles = (
                select(Role.code)
                .join(RolePermission)
                .join(Permission)
                .where(Permission.is_system_management.is_(True))
            )
            system_role_ids = (
                select(Role.id)
                .join(RolePermission)
                .join(Permission)
                .where(Permission.is_system_management.is_(True))
            )
            system_groups = select(GroupRole.group_id).where(GroupRole.role_id.in_(system_role_ids))
            await db.execute(
                soft_delete(UserRole).where(
                    UserRole.user_id == identifier, UserRole.role.in_(system_roles)
                )
            )
            await db.execute(
                soft_delete(UserPermission).where(
                    UserPermission.user_id == identifier,
                    UserPermission.permission_id.in_(
                        select(Permission.id).where(Permission.is_system_management.is_(True))
                    ),
                )
            )
            await db.execute(
                soft_delete(GroupMember).where(
                    GroupMember.user_id == identifier,
                    or_(
                        GroupMember.group_id.in_(system_groups),
                        GroupMember.group_id.in_(
                            select(GroupPermission.group_id)
                            .join(Permission)
                            .where(Permission.is_system_management.is_(True))
                        ),
                    ),
                )
            )
            for cls in [AdminGrantableRole, AdminGrantablePermission, AdminManageableGroup]:
                await db.execute(soft_delete(cls).where(cls.admin_id == identifier))
        user.account_type = body.account_type
        user.auth_version += 1
        user.version += 1
    return await m.finish(
        user,
        "access.identity_changed",
        dict(
            id=str(identifier),
            version=user.version,
            account_type=user.account_type,
            reason=body.reason,
        ),
        before,
    )


@router.get("/roles")
async def roles(actor: CurrentUser, db: DatabaseSession):
    ensure_permission(actor, "role:list")
    result = []
    for role in (await db.scalars(select(Role).order_by(Role.code))).all():
        pids = list(
            (
                await db.scalars(
                    select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
                )
            ).all()
        )
        result.append(
            dict(
                **serial(
                    role, ["id", "code", "name", "description", "active", "is_builtin", "version"]
                ),
                permission_ids=list(map(str, pids)),
            )
        )
    return result


async def validate_role_permissions(db, role, ids):
    permissions = await catalog_permissions(db, ids)
    codes = {p.code for p in permissions}
    if codes & (SUPER_ONLY | SPECIAL):
        raise AppError(403, "FORBIDDEN", "仅超管或专项直接授权的权限不能放入角色")
    if any(not set(p.dependencies) <= codes for p in permissions):
        raise AppError(400, "VALIDATION_ERROR", "角色必须包含所有权限依赖")
    if role and role.code in {"EMPLOYEE", "admin_base", "SUPER_ADMIN"}:
        old = set(
            (
                await db.scalars(
                    select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
                )
            ).all()
        )
        if old != ids:
            raise AppError(403, "FORBIDDEN", "受保护基础角色的权限不能修改")
    if role and any(p.is_system_management for p in permissions):
        direct = await db.scalar(
            select(User.id)
            .join(UserRole, UserRole.user_id == User.id)
            .where(
                UserRole.role == role.code,
                User.account_type == "employee",
                User.deleted_at.is_(None),
            )
        )
        inherited = await db.scalar(
            select(User.id)
            .join(GroupMember, GroupMember.user_id == User.id)
            .join(GroupRole, GroupRole.group_id == GroupMember.group_id)
            .where(
                GroupRole.role_id == role.id,
                User.account_type == "employee",
                User.deleted_at.is_(None),
            )
        )
        if direct or inherited:
            raise AppError(403, "FORBIDDEN", "角色关联普通员工，不能加入系统管理权限")


@router.post("/roles", status_code=201)
async def create_role(
    body: schema.RoleCreate, actor: CurrentUser, db: DatabaseSession, request: Request
):
    m = await Mutation(db, actor, request).start("role:create", True)
    if m.cached:
        return m.cached
    await validate_role_permissions(db, None, body.permission_ids)
    if await db.scalar(
        select(Role.id)
        .where(func.lower(Role.code) == body.code.lower())
        .execution_options(include_deleted=True)
    ):
        raise AppError(409, "STATE_CONFLICT", "角色编码已存在")
    role = Role(code=body.code, name=body.name, description=body.description, is_builtin=False)
    db.add(role)
    await db.flush()
    await save_links(
        db, [RolePermission(role_id=role.id, permission_id=i) for i in body.permission_ids]
    )
    return await m.finish(
        role,
        "access.role_created",
        dict(
            id=str(role.id),
            version=role.version,
            name=role.name,
            permission_ids=sorted(map(str, body.permission_ids)),
        ),
    )


@router.patch("/roles/{identifier}")
async def edit_role(
    identifier: uuid.UUID,
    body: schema.RoleEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("role:update", True)
    role = await row_or_404(db, Role, identifier)
    if m.cached:
        return m.cached
    version(role, body.expected_version)
    if role.code in {"EMPLOYEE", "admin_base", "SUPER_ADMIN"} and not body.active:
        raise AppError(403, "FORBIDDEN", "受保护基础角色不能停用")
    await validate_role_permissions(db, role, body.permission_ids)
    before = dict(
        **serial(role, ["name", "active", "version"]),
        permission_codes=sorted(await role_permission_codes(db, {identifier})),
    )
    role.name = body.name
    role.description = body.description
    role.active = body.active
    role.version += 1
    await db.execute(soft_delete(RolePermission).where(RolePermission.role_id == identifier))
    await save_links(
        db, [RolePermission(role_id=identifier, permission_id=i) for i in body.permission_ids]
    )
    return await m.finish(
        role,
        "access.role_changed",
        dict(
            id=str(identifier),
            version=role.version,
            active=role.active,
            permission_ids=sorted(map(str, body.permission_ids)),
            reason=body.reason,
        ),
        before,
    )


@router.delete("/roles/{identifier}")
async def delete_role(
    identifier: uuid.UUID,
    body: schema.Change,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("role:delete", True)
    row = await row_or_404(db, Role, identifier)
    if m.cached:
        return m.cached
    version(row, body.expected_version)
    if row.is_builtin:
        raise AppError(403, "FORBIDDEN", "内置角色不能删除")
    if (
        await db.scalar(select(UserRole.id).where(UserRole.role == row.code))
        or await db.scalar(select(GroupRole.group_id).where(GroupRole.role_id == identifier))
        or await db.scalar(
            select(AdminGrantableRole.admin_id).where(AdminGrantableRole.role_id == identifier)
        )
    ):
        raise AppError(409, "STATE_CONFLICT", "角色仍关联用户、组或委派范围，请先解除关联")
    await db.execute(soft_delete(RolePermission).where(RolePermission.role_id == identifier))
    row.is_delete = True
    return await m.finish(
        row, "access.role_deleted", dict(id=str(identifier), deleted=True, reason=body.reason)
    )


async def manageable_group(db, actor, identifier):
    group = await row_or_404(db, UserGroup, identifier)
    if actor.account_type != "super_admin" and not await get_live(
        db, AdminManageableGroup, (actor.id, identifier)
    ):
        raise AppError(404, "NOT_FOUND", "用户组不存在或不在管理范围")
    return group


@router.get("/groups")
async def groups(actor: CurrentUser, db: DatabaseSession):
    ensure_permission(actor, "group:list")
    query = select(UserGroup).where(UserGroup.deleted_at.is_(None)).order_by(UserGroup.name)
    if actor.account_type != "super_admin":
        query = query.where(
            UserGroup.id.in_(
                select(AdminManageableGroup.group_id).where(
                    AdminManageableGroup.admin_id == actor.id
                )
            )
        )
    result = []
    for row in (await db.scalars(query)).all():
        members = (
            await db.execute(
                select(GroupMember, User)
                .join(User, User.id == GroupMember.user_id)
                .where(GroupMember.group_id == row.id, User.deleted_at.is_(None))
            )
        ).all()
        role_ids = (
            await db.scalars(select(GroupRole.role_id).where(GroupRole.group_id == row.id))
        ).all()
        permission_ids = (
            await db.scalars(
                select(GroupPermission.permission_id).where(GroupPermission.group_id == row.id)
            )
        ).all()
        visible_members = [
            (m, u)
            for m, u in members
            if actor.account_type == "super_admin"
            or (u.account_type == "employee" and u.id != actor.id)
        ]
        result.append(
            dict(
                **serial(
                    row,
                    [
                        "id",
                        "code",
                        "name",
                        "description",
                        "active",
                        "version",
                        "legacy_role_code",
                        "legacy_source",
                    ],
                ),
                role_ids=list(map(str, role_ids)),
                permission_ids=list(map(str, permission_ids)),
                members=[
                    dict(
                        id=str(u.id),
                        username=u.username,
                        version=u.version,
                        added_by=str(m.added_by),
                        editable=actor.account_type == "super_admin" or m.added_by == actor.id,
                    )
                    for m, u in visible_members
                ],
            )
        )
    return result


async def check_group_roles(db, group, ids, permission_ids=()):
    await grantable_roles(db, ids, bool(group and group.legacy_role_code))
    direct_permissions = await catalog_permissions(db, set(permission_ids))
    codes = await role_permission_codes(db, ids) | {p.code for p in direct_permissions}
    if any(not set(PERMISSIONS[code][3]) <= codes for code in codes):
        raise AppError(400, "VALIDATION_ERROR", "组权限必须包含所需的依赖权限")
    if codes & (SUPER_ONLY | SPECIAL):
        raise AppError(403, "FORBIDDEN", "组不能授予受保护权限")
    if (
        any(PERMISSIONS[c][2] for c in codes)
        and group
        and await db.scalar(
            select(User.id)
            .join(GroupMember)
            .where(
                GroupMember.group_id == group.id,
                User.account_type == "employee",
                User.deleted_at.is_(None),
            )
        )
    ):
        raise AppError(403, "FORBIDDEN", "组含普通员工，不能绑定系统管理角色")


@router.post("/groups", status_code=201)
async def create_group(
    body: schema.GroupCreate, actor: CurrentUser, db: DatabaseSession, request: Request
):
    m = await Mutation(db, actor, request).start("group:create", True)
    if m.cached:
        return m.cached
    await check_group_roles(db, None, body.role_ids, body.permission_ids)
    if await db.scalar(
        select(UserGroup.id)
        .where(
            or_(
                func.lower(UserGroup.code) == body.code.lower(),
                (UserGroup.name == body.name) & UserGroup.is_delete.is_(False),
            )
        )
        .execution_options(include_deleted=True)
    ):
        raise AppError(409, "STATE_CONFLICT", "组编码或有效名称已存在")
    row = UserGroup(
        code=body.code, name=body.name, description=body.description, created_by=actor.id
    )
    db.add(row)
    await db.flush()
    await save_links(
        db, [GroupRole(group_id=row.id, role_id=i, grantor_id=actor.id) for i in body.role_ids]
    )
    await save_links(
        db,
        [
            GroupPermission(group_id=row.id, permission_id=i, grantor_id=actor.id)
            for i in body.permission_ids
        ],
    )
    return await m.finish(
        row,
        "access.group_created",
        dict(
            id=str(row.id),
            version=row.version,
            role_ids=sorted(map(str, body.role_ids)),
            permission_ids=sorted(map(str, body.permission_ids)),
        ),
    )


@router.patch("/groups/{identifier}")
async def edit_group(
    identifier: uuid.UUID,
    body: schema.GroupEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("group:update", True)
    row = await manageable_group(db, actor, identifier)
    if m.cached:
        return m.cached
    version(row, body.expected_version)
    previous_permissions = set(
        (
            await db.scalars(
                select(GroupPermission.permission_id).where(GroupPermission.group_id == identifier)
            )
        ).all()
    )
    permission_ids = (
        body.permission_ids if body.permission_ids is not None else previous_permissions
    )
    await check_group_roles(db, row, body.role_ids, permission_ids)
    before = dict(
        **serial(row, ["name", "active", "version"]),
        permission_ids=sorted(map(str, previous_permissions)),
    )
    row.name = body.name
    row.description = body.description
    row.active = body.active
    row.version += 1
    if body.permission_ids is not None:
        await db.execute(soft_delete(GroupPermission).where(GroupPermission.group_id == identifier))
        await save_links(
            db,
            [
                GroupPermission(group_id=identifier, permission_id=i, grantor_id=actor.id)
                for i in permission_ids
            ],
        )
    await db.execute(soft_delete(GroupRole).where(GroupRole.group_id == identifier))
    await save_links(
        db, [GroupRole(group_id=identifier, role_id=i, grantor_id=actor.id) for i in body.role_ids]
    )
    return await m.finish(
        row,
        "access.group_changed",
        dict(
            id=str(identifier),
            version=row.version,
            active=row.active,
            role_ids=sorted(map(str, body.role_ids)),
            permission_ids=sorted(map(str, permission_ids)),
            reason=body.reason,
        ),
        before,
    )


@router.delete("/groups/{identifier}")
async def delete_group(
    identifier: uuid.UUID,
    body: schema.Change,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("group:delete", True)
    row = await manageable_group(db, actor, identifier)
    if m.cached:
        return m.cached
    version(row, body.expected_version)
    for cls in [GroupRole, GroupPermission, GroupMember, AdminManageableGroup]:
        await db.execute(soft_delete(cls).where(cls.group_id == identifier))
    row.is_delete = True
    row.deleted_at = datetime.now(UTC)
    row.active = False
    row.version += 1
    return await m.finish(
        row,
        "access.group_deleted",
        dict(id=str(identifier), version=row.version, deleted=True, reason=body.reason),
    )


@router.post("/groups/{identifier}/members")
async def edit_member(
    identifier: uuid.UUID,
    body: schema.MemberEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("group:member:update")
    group = await manageable_group(db, actor, identifier)
    user = await target_user(db, actor, body.user_id)
    if m.cached:
        return m.cached
    version(group, body.expected_version)
    version(user, body.expected_user_version)
    role_ids = set(
        (await db.scalars(select(GroupRole.role_id).where(GroupRole.group_id == identifier))).all()
    )
    permission_ids = set(
        (
            await db.scalars(
                select(GroupPermission.permission_id).where(GroupPermission.group_id == identifier)
            )
        ).all()
    )
    await check_grants(
        db,
        actor,
        user,
        role_ids,
        permission_ids,
        actor.account_type == "super_admin" and bool(group.legacy_role_code),
    )
    existing = await db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == identifier, GroupMember.user_id == user.id
        )
    )
    if body.action == "ADD":
        if not existing:
            db.add(GroupMember(group_id=identifier, user_id=user.id, added_by=actor.id))
    elif existing:
        if actor.account_type != "super_admin" and existing.added_by != actor.id:
            raise AppError(403, "FORBIDDEN", "只能移除本人建立的成员来源")
        existing.is_delete = True
    user.version += 1
    group.version += 1
    return await m.finish(
        group,
        "access.member_changed",
        dict(
            id=str(identifier),
            version=group.version,
            user_id=str(user.id),
            user_version=user.version,
            action=body.action,
            reason=body.reason,
        ),
    )


@router.get("/menus")
async def menus(actor: CurrentUser, db: DatabaseSession):
    ensure_permission(actor, "menu:list")
    result = []
    for row in (await db.scalars(select(Menu).order_by(Menu.sort, Menu.name))).all():
        ids = (
            await db.scalars(
                select(MenuPermission.permission_id).where(MenuPermission.menu_id == row.id)
            )
        ).all()
        result.append(
            dict(
                **serial(
                    row,
                    [
                        "id",
                        "parent_id",
                        "name",
                        "kind",
                        "path",
                        "component_key",
                        "external_url",
                        "icon",
                        "sort",
                        "active",
                        "hidden",
                        "version",
                    ],
                ),
                permission_ids=list(map(str, ids)),
            )
        )
    return dict(
        items=result,
        components={k: dict(name=v[0], path=v[1], permissions=v[2]) for k, v in COMPONENTS.items()},
        permission_options=[
            serial(p, ["id", "code", "name", "module", "is_system_management", "dependencies"])
            for p in (
                await db.scalars(select(Permission).order_by(Permission.module, Permission.code))
            ).all()
        ],
    )


async def validate_menu(db, body, identifier=None):
    if body.parent_id:
        parent = await row_or_404(db, Menu, body.parent_id)
        if parent.kind != "DIRECTORY":
            raise AppError(400, "VALIDATION_ERROR", "父菜单必须是目录")
        visited = set()
        while parent:
            if parent.id == identifier or parent.id in visited:
                raise AppError(400, "VALIDATION_ERROR", "父菜单不能是自身或后代")
            visited.add(parent.id)
            parent = await get_live(db, Menu, parent.parent_id) if parent.parent_id else None
    permissions = await catalog_permissions(db, body.permission_ids)
    path = None
    if body.kind == "PAGE":
        component = COMPONENTS.get(body.component_key)
        if not component:
            raise AppError(400, "VALIDATION_ERROR", "只能选择已实现的页面组件")
        if body.external_url:
            raise AppError(400, "VALIDATION_ERROR", "站内页面不能配置外链")
        path = component[1]
        if not set(component[2]) <= {p.code for p in permissions}:
            raise AppError(400, "VALIDATION_ERROR", "菜单不能删除页面必需的权限")
    elif body.kind == "EXTERNAL":
        parsed = urlsplit(body.external_url or "")
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or body.component_key
        ):
            raise AppError(400, "VALIDATION_ERROR", "外链仅允许不含凭据的 HTTP 或 HTTPS URL")
    elif body.component_key or body.external_url:
        raise AppError(400, "VALIDATION_ERROR", "目录不能指定组件或外链")
    if path:
        q = select(Menu.id).where(Menu.path == path)
        if identifier:
            q = q.where(Menu.id != identifier)
        if await db.scalar(q):
            raise AppError(409, "STATE_CONFLICT", "页面路由已配置，请编辑现有菜单")
    return path


@router.post("/menus", status_code=201)
async def create_menu(
    body: schema.MenuCreate, actor: CurrentUser, db: DatabaseSession, request: Request
):
    m = await Mutation(db, actor, request).start("menu:create")
    if m.cached:
        return m.cached
    path = await validate_menu(db, body)
    row = Menu(**body.model_dump(exclude={"permission_ids"}), path=path)
    db.add(row)
    await db.flush()
    await save_links(
        db, [MenuPermission(menu_id=row.id, permission_id=i) for i in body.permission_ids]
    )
    return await m.finish(
        row, "access.menu_created", dict(id=str(row.id), version=row.version, name=row.name)
    )


@router.patch("/menus/{identifier}")
async def edit_menu(
    identifier: uuid.UUID,
    body: schema.MenuEdit,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("menu:update")
    row = await row_or_404(db, Menu, identifier)
    if m.cached:
        return m.cached
    version(row, body.expected_version)
    path = await validate_menu(db, body, identifier)
    before = serial(row, ["name", "active", "hidden", "parent_id", "sort", "version"])
    if row.component_key in {
        "dashboard",
        "assistant",
        "my-access",
        "access-menus",
        "access-delegation",
    } and (
        not body.active or body.hidden or body.parent_id or body.component_key != row.component_key
    ):
        raise AppError(403, "FORBIDDEN", "保留入口不能停用、隐藏或移入目录")
    for key, value in body.model_dump(
        exclude={"permission_ids", "expected_version", "reason", "confirmed"}
    ).items():
        setattr(row, key, value)
    row.path = path
    row.version += 1
    await db.execute(soft_delete(MenuPermission).where(MenuPermission.menu_id == identifier))
    await save_links(
        db, [MenuPermission(menu_id=identifier, permission_id=i) for i in body.permission_ids]
    )
    return await m.finish(
        row,
        "access.menu_changed",
        dict(
            id=str(identifier),
            version=row.version,
            name=row.name,
            hidden=row.hidden,
            active=row.active,
            reason=body.reason,
        ),
        before,
    )


@router.delete("/menus/{identifier}")
async def delete_menu(
    identifier: uuid.UUID,
    body: schema.Change,
    actor: CurrentUser,
    db: DatabaseSession,
    request: Request,
):
    m = await Mutation(db, actor, request).start("menu:delete")
    row = await row_or_404(db, Menu, identifier)
    if m.cached:
        return m.cached
    version(row, body.expected_version)
    if row.component_key in {
        "dashboard",
        "assistant",
        "my-access",
        "access-menus",
        "access-delegation",
    }:
        raise AppError(403, "FORBIDDEN", "保留入口不能删除")
    if await db.scalar(select(Menu.id).where(Menu.parent_id == identifier)):
        raise AppError(409, "STATE_CONFLICT", "请先移走或删除子菜单")
    await db.execute(soft_delete(MenuPermission).where(MenuPermission.menu_id == identifier))
    row.is_delete = True
    return await m.finish(
        row, "access.menu_deleted", dict(id=str(identifier), deleted=True, reason=body.reason)
    )
