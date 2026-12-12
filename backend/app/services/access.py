"""Live authorization calculation. No permission cache can resurrect revoked grants."""

from collections import defaultdict

from sqlalchemy import select

from app.core.errors import AppError
from app.core.rbac_catalog import BUSINESS_ROLES, COMPONENTS, PERMISSIONS, SPECIAL, SUPER_ONLY
from app.models.rbac import (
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


def allowed_identity(user, permission):
    if user.account_type == "super_admin":
        return True
    if permission in SUPER_ONLY:
        return False
    return user.account_type == "admin" or not PERMISSIONS.get(permission, ("", "", True, []))[2]


async def execute_current(session, statement):
    return await session.execute(statement.execution_options(populate_existing=True))


async def load_access(session, user):
    """Always use current DB relations; disabled origins remain visible in explanations."""
    await session.refresh(user, ["is_active", "is_delete", "account_type", "auth_version"])
    sources = defaultdict(list)
    role_codes = set()
    inherited = (
        await execute_current(
            session,
            select(GroupMember, UserGroup, Role)
            .join(UserGroup, UserGroup.id == GroupMember.group_id)
            .join(GroupRole, GroupRole.group_id == UserGroup.id)
            .join(Role, Role.id == GroupRole.role_id)
            .where(GroupMember.user_id == user.id, UserGroup.deleted_at.is_(None)),
        )
    ).all()
    role_ids = {role.id for _, _, role in inherited}
    role_permissions = defaultdict(list)
    if role_ids:
        for rid, permission in (
            await execute_current(
                session,
                select(RolePermission.role_id, Permission.code)
                .join(Permission)
                .where(RolePermission.role_id.in_(role_ids)),
            )
        ).all():
            role_permissions[rid].append(permission)
    for member, group, role in inherited:
        enabled = group.active and role.active
        if enabled:
            role_codes.add(role.code)
        for code in role_permissions[role.id]:
            sources[code].append(
                dict(
                    kind="GROUP_ROLE",
                    group=group.name,
                    group_id=str(group.id),
                    role=role.name,
                    role_code=role.code,
                    grantor_id=str(member.added_by),
                    enabled=enabled,
                )
            )
    for grant, group, code in (
        await execute_current(
            session,
            select(GroupPermission, UserGroup, Permission.code)
            .join(UserGroup, UserGroup.id == GroupPermission.group_id)
            .join(Permission, Permission.id == GroupPermission.permission_id)
            .join(GroupMember, GroupMember.group_id == UserGroup.id)
            .where(GroupMember.user_id == user.id, UserGroup.deleted_at.is_(None)),
        )
    ).all():
        sources[code].append(
            dict(
                kind="GROUP_PERMISSION",
                group=group.name,
                group_id=str(group.id),
                grantor_id=str(grant.grantor_id),
                enabled=group.active,
            )
        )
    for grant, code in (
        await execute_current(
            session,
            select(UserPermission, Permission.code)
            .join(Permission)
            .where(UserPermission.user_id == user.id),
        )
    ).all():
        sources[code].append(
            dict(kind="USER_PERMISSION", grantor_id=str(grant.grantor_id), enabled=True)
        )
    # Preserve fixed operational identity abilities only for the protected super-admin.
    if user.account_type == "super_admin":
        for code in PERMISSIONS:
            sources[code].append(dict(kind="PROTECTED_IDENTITY", enabled=True))
    candidates = {
        code
        for code, origins in sources.items()
        if code in PERMISSIONS
        and allowed_identity(user, code)
        and any(
            origin["enabled"]
            and (code not in SPECIAL or origin["kind"] in {"USER_PERMISSION", "PROTECTED_IDENTITY"})
            for origin in origins
        )
    }
    effective = set(candidates)
    while True:
        invalid = {code for code in effective if not set(PERMISSIONS[code][3]) <= effective}
        if not invalid:
            break
        effective -= invalid
    if not user.is_active or user.is_delete or user.deleted_at:
        effective.clear()
    runtime = role_codes & BUSINESS_ROLES
    explicit_business = any(
        origin["enabled"]
        and (
            origin["kind"] in {"GROUP_PERMISSION", "USER_PERMISSION"}
            or origin.get("role_code") not in {"TECH_ADMIN", None}
        )
        for origin in sources.get("procurement:use", [])
    )
    if user.account_type == "employee" or ("procurement:use" in effective and explicit_business):
        runtime.add("EMPLOYEE")
    # Business services retain their row-level checks; a business role never sets account_type.
    if "supplier:manage" in effective or "procurement:fulfill" in effective:
        runtime.add("PROCUREMENT")
    if "approval:use" in effective:
        runtime.add("APPROVER")
    if "ops:view" in effective:
        runtime.add("TECH_ADMIN")
    if user.account_type == "super_admin":
        runtime |= {"SUPER_ADMIN", "ADMIN"}
    elif user.account_type == "admin" and "ADMIN" in role_codes:
        runtime.add("ADMIN")
    user._effective_roles = runtime
    user._permissions = effective
    user._access_details = [
        dict(
            code=code,
            name=PERMISSIONS[code][0],
            effective=code in effective,
            reason=""
            if code in effective
            else ("身份不允许" if not allowed_identity(user, code) else "来源停用或依赖未满足"),
            sources=origins,
        )
        for code, origins in sorted(sources.items())
        if code in PERMISSIONS
    ]
    return user


def ensure_permission(user, code):
    if code not in user.permissions:
        raise AppError(403, "FORBIDDEN", "无权执行此操作", {"permission": code})


def endpoint_permission(path, method):
    """Fixed APIs are authoritative. Menu edits never create or weaken an API permission."""
    path = path.removeprefix("/api/v1")
    if path.startswith(("/auth/", "/access", "/admin/")):
        return None
    read = method in {"GET", "HEAD"}
    if (
        path.startswith("/suppliers")
        or path.startswith("/supplier-quotes")
        or path.startswith("/supplier-dossiers")
    ):
        return "supplier:view" if read else "supplier:manage"
    if path.startswith("/inventory"):
        return "inventory:view" if read else "inventory:manage"
    if path.startswith("/approvals"):
        return "approval:use"
    if path.startswith(("/workflows", "/mcp")):
        return "ops:view"
    if path.startswith("/knowledge"):
        return "knowledge:use"
    if path.startswith("/chat/") and path.endswith(
        (
            "/progress-candidates",
            "/confirm-progress",
            "/reminder-decision",
        )
    ):
        return "procurement:use"
    if (
        path.startswith("/chat/")
        and method == "POST"
        and (
            path.endswith("/messages")
            or path.endswith("/confirm-intent")
            or path.endswith("/parse-intent")
        )
    ):
        return "procurement:use"
    if path.startswith("/procurements"):
        return (
            "procurement:fulfill" if path.endswith("/fulfillment-transition") else "procurement:use"
        )
    return None


async def visible_menus(session, user):
    rows = list((await session.scalars(select(Menu).order_by(Menu.sort, Menu.name))).all())
    requirements = defaultdict(set)
    for mid, code in (
        await execute_current(
            session, select(MenuPermission.menu_id, Permission.code).join(Permission)
        )
    ).all():
        requirements[mid].add(code)
    by_id = {row.id: row for row in rows}

    def ancestors_enabled(row):
        seen = {row.id}
        while row.parent_id:
            row = by_id.get(row.parent_id)
            if not row or not row.active or row.hidden or row.id in seen:
                return False
            seen.add(row.id)
        return True

    visible = set()
    for row in rows:
        required = requirements[row.id] | set(COMPONENTS.get(row.component_key, ("", "", []))[2])
        if (
            row.kind != "DIRECTORY"
            and row.active
            and not row.hidden
            and required <= set(user.permissions)
            and ancestors_enabled(row)
        ):
            visible.add(row.id)
            parent = row.parent_id
            while parent:
                visible.add(parent)
                parent = by_id[parent].parent_id
    return [
        dict(
            id=str(row.id),
            parent_id=str(row.parent_id) if row.parent_id else None,
            name=row.name,
            path=row.path,
            component_key=row.component_key,
            kind=row.kind,
            external_url=row.external_url,
            icon=row.icon,
            sort=row.sort,
            permissions=sorted(requirements[row.id]),
        )
        for row in rows
        if row.id in visible
    ]
