"""Old role bundles are represented by explicit groups, never direct user grants."""

import uuid

from sqlalchemy import select

from app.core.errors import AppError
from app.db.soft_delete import save_links, soft_delete
from app.models.identity import User
from app.models.rbac import GroupMember, GroupPermission, GroupRole, Role, RolePermission, UserGroup

ROLE_GROUP_NAMESPACE = uuid.UUID("0b619b86-fce3-479d-90d2-bfd0e8f21bfa")
PROTECTED_SYSTEM_ROLES = {"EMPLOYEE", "admin_base", "SUPER_ADMIN", "ADMIN"}


async def ensure_role_group(session, code, grantor_id=None, source="SYSTEM"):
    role = await session.scalar(select(Role).where(Role.code == code))
    if role is None or code == "SUPER_ADMIN":
        raise AppError(400, "VALIDATION_ERROR", "受保护管理身份不能通过角色组新增")
    key = f"{code}:{grantor_id or 'SYSTEM'}:{source}"
    group_id = uuid.uuid5(ROLE_GROUP_NAMESPACE, key)
    group = await session.scalar(select(UserGroup).where(UserGroup.id == group_id))
    if group is None:
        old = await session.scalar(
            select(UserGroup)
            .where(UserGroup.id == group_id)
            .execution_options(include_deleted=True)
        )
        if old is not None:
            raise AppError(409, "STATE_CONFLICT", "旧角色兼容组已删除，请在用户组中明确配置新授权")
        owner_id = grantor_id or await session.scalar(
            select(User.id)
            .where(User.account_type == "super_admin")
            .order_by(User.created_at, User.id)
        )
        if owner_id is None:
            raise AppError(409, "STATE_CONFLICT", "缺少可维护兼容组的超级管理员")
        group = UserGroup(
            id=group_id,
            code="role_" + group_id.hex[:26],
            name=f"{role.name}·兼容组·{group_id.hex[:8]}",
            description="旧角色权限集合，用户通过组成员关系继承。个人额外权限单独维护。",
            created_by=owner_id,
            legacy_role_code=code,
            legacy_grantor_id=grantor_id,
            legacy_source=source,
        )
        session.add(group)
        await session.flush()
        await save_links(
            session, [GroupRole(group_id=group.id, role_id=role.id, grantor_id=owner_id)]
        )
    current_roles = set(
        (
            await session.scalars(select(GroupRole.role_id).where(GroupRole.group_id == group.id))
        ).all()
    )
    has_direct = await session.scalar(
        select(GroupPermission.permission_id).where(GroupPermission.group_id == group.id).limit(1)
    )
    if not group.active or current_roles != {role.id} or has_direct:
        raise AppError(409, "STATE_CONFLICT", "兼容组配置已经改变，请在用户组页面明确维护成员")
    return group


async def add_role_member(session, user_id, code, actor_id, source="SYSTEM", grantor_id=None):
    group = await ensure_role_group(session, code, grantor_id, source)
    existing = await session.scalar(
        select(GroupMember).where(GroupMember.group_id == group.id, GroupMember.user_id == user_id)
    )
    if existing is None:
        session.add(GroupMember(group_id=group.id, user_id=user_id, added_by=actor_id))
    return group


async def replace_legacy_roles(
    session, actor, user, roles, allowed_role_ids=None, allowed_permission_ids=None
):
    """Compatibility for old clients; new UI manages group membership explicitly."""
    links = (
        await session.execute(
            select(GroupMember, UserGroup, Role)
            .join(UserGroup, UserGroup.id == GroupMember.group_id)
            .join(Role, Role.code == UserGroup.legacy_role_code)
            .where(GroupMember.user_id == user.id)
        )
    ).all()
    for member, group, role in links:
        if group.legacy_source == "SYSTEM" and role.code in PROTECTED_SYSTEM_ROLES:
            continue
        if actor.account_type != "super_admin" and (
            group.legacy_grantor_id != actor.id
            or allowed_role_ids is None
            or str(role.id) not in allowed_role_ids
        ):
            continue
        if actor.account_type != "super_admin":
            actual_roles = set(
                (
                    await session.scalars(
                        select(GroupRole.role_id).where(GroupRole.group_id == group.id)
                    )
                ).all()
            )
            actual_permissions = set(
                (
                    await session.scalars(
                        select(RolePermission.permission_id).where(
                            RolePermission.role_id.in_(actual_roles)
                        )
                    )
                ).all()
            )
            actual_permissions |= set(
                (
                    await session.scalars(
                        select(GroupPermission.permission_id).where(
                            GroupPermission.group_id == group.id
                        )
                    )
                ).all()
            )
            if not {str(i) for i in actual_roles} <= (allowed_role_ids or set()) or not {
                str(i) for i in actual_permissions
            } <= (allowed_permission_ids or set()):
                continue
        await session.execute(soft_delete(GroupMember).where(GroupMember.id == member.id))
    for role in roles:
        await add_role_member(session, user.id, role.code, actor.id, "DIRECT", actor.id)
