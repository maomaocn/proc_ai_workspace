from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.chat import ChatSession


class Department(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "departments"

    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    users: Mapped[list[User]] = relationship(back_populates="department")


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    department_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    manager_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    auth_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    can_manage_knowledge_categories: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )

    account_type: Mapped[str] = mapped_column(
        String(16), default="employee", server_default="employee"
    )
    nickname: Mapped[str] = mapped_column(String(100), default="", server_default="")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    __table_args__ = (
        CheckConstraint("manager_id IS NULL OR manager_id <> id", name="ck_users_manager_not_self"),
        CheckConstraint(
            "account_type IN ('employee','admin','super_admin')", name="ck_users_account_type"
        ),
    )

    @property
    def permissions(self) -> list[str]:
        return sorted(getattr(self, "_permissions", set()))

    department: Mapped[Department] = relationship(back_populates="users")
    role_assignments: Mapped[list[UserRole]] = relationship(
        back_populates="user",
        foreign_keys="UserRole.user_id",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    chat_sessions: Mapped[list[ChatSession]] = relationship(back_populates="owner")

    @property
    def roles(self) -> set[str]:
        if hasattr(self, "_effective_roles"):
            return self._effective_roles
        roles = {assignment.role for assignment in self.role_assignments}
        if "SUPER_ADMIN" in roles:
            roles.add("ADMIN")
        return roles


class UserRole(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        Index(
            "uq_user_roles_source",
            "user_id",
            "role",
            text("COALESCE(grantor_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            unique=True,
            postgresql_where=text("is_delete = false"),
        ),
    )
    grantor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    source: Mapped[str] = mapped_column(String(16), default="SYSTEM", server_default="SYSTEM")

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("roles.code", ondelete="RESTRICT", name="fk_user_roles_role"),
        nullable=False,
        index=True,
    )

    user: Mapped[User] = relationship(back_populates="role_assignments", foreign_keys=[user_id])
