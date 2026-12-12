"""Normalized authorization relations; catalog data is never stored on user strings."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class Versioned:
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class Role(UUIDPrimaryKeyMixin, TimestampMixin, Versioned, Base):
    __tablename__ = "roles"
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class Permission(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "permissions"
    code: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    module: Mapped[str] = mapped_column(String(40))
    is_system_management: Mapped[bool] = mapped_column(Boolean)
    dependencies: Mapped[list] = mapped_column(JSONB, default=list, server_default="[]")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class UserPermission(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "user_permissions"
    __table_args__ = (
        Index(
            "uq_user_permissions_source",
            "user_id",
            "permission_id",
            "grantor_id",
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="RESTRICT"), index=True
    )
    grantor_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )


class UserGroup(UUIDPrimaryKeyMixin, TimestampMixin, Versioned, Base):
    __tablename__ = "user_groups"
    legacy_role_code: Mapped[str | None] = mapped_column(String(32))
    legacy_grantor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    legacy_source: Mapped[str | None] = mapped_column(String(16))
    __table_args__ = (
        Index(
            "uq_user_groups_active_name",
            "name",
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
    )
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class GroupMember(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "user_group_members"
    __table_args__ = (
        Index(
            "uq_group_members_group_user",
            "group_id",
            "user_id",
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_groups.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    added_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )


class GroupRole(Base):
    __tablename__ = "group_roles"
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_groups.id", ondelete="RESTRICT"), primary_key=True
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    grantor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class GroupPermission(Base):
    __tablename__ = "group_permissions"
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_groups.id", ondelete="RESTRICT"), primary_key=True
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    grantor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AdminGrantableRole(Base):
    __tablename__ = "admin_grantable_roles"
    admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class AdminGrantablePermission(Base):
    __tablename__ = "admin_grantable_permissions"
    admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class AdminManageableGroup(Base):
    __tablename__ = "admin_manageable_groups"
    admin_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    group_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("user_groups.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class Menu(UUIDPrimaryKeyMixin, TimestampMixin, Versioned, Base):
    __tablename__ = "menus"
    __table_args__ = (
        Index(
            "uq_menus_active_path", "path", unique=True, postgresql_where=text("is_delete = false")
        ),
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("menus.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(16), default="PAGE", server_default="PAGE")
    path: Mapped[str | None] = mapped_column(String(255))
    component_key: Mapped[str | None] = mapped_column(String(64))
    external_url: Mapped[str | None] = mapped_column(String(1000))
    icon: Mapped[str] = mapped_column(String(40), default="menu", server_default="menu")
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class MenuPermission(Base):
    __tablename__ = "menu_permissions"
    menu_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("menus.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
