import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Change(Strict):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=2, max_length=500)
    confirmed: Literal[True]


class UserCreate(Strict):
    username: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{2,63}$")
    nickname: str = Field(default="", max_length=100)
    department_id: uuid.UUID
    password: str = Field(min_length=12, max_length=128)
    confirm_password: str = Field(min_length=12, max_length=128)
    account_type: Literal["employee", "admin"] = "employee"
    operator_password: str | None = None
    confirmed: Literal[True]


class UserEdit(Change):
    nickname: str = Field(max_length=100)
    department_id: uuid.UUID
    is_active: bool


class GrantEdit(Change):
    role_ids: set[uuid.UUID] | None = Field(default=None, max_length=100)
    permission_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)


class IdentityEdit(Change):
    account_type: Literal["employee", "admin"]
    operator_password: str


class DelegationEdit(GrantEdit):
    role_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)
    group_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)
    allow_create_admin: bool = False
    operator_password: str


class RoleCreate(Strict):
    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{1,31}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    permission_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)


class RoleEdit(Change):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    active: bool
    permission_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)


class GroupCreate(Strict):
    permission_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)
    code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{1,31}$")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    role_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)


class GroupEdit(Change):
    permission_ids: set[uuid.UUID] | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    active: bool
    role_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)


class MemberEdit(Change):
    user_id: uuid.UUID
    expected_user_version: int = Field(ge=1)
    action: Literal["ADD", "REMOVE"]


class MenuCreate(Strict):
    name: str = Field(min_length=1, max_length=100)
    parent_id: uuid.UUID | None = None
    kind: Literal["DIRECTORY", "PAGE", "EXTERNAL"] = "PAGE"
    component_key: str | None = None
    external_url: str | None = Field(default=None, max_length=1000)
    icon: str = Field(default="menu", max_length=40)
    sort: int = Field(default=0, ge=-10000, le=10000)
    active: bool = True
    hidden: bool = False
    permission_ids: set[uuid.UUID] = Field(default_factory=set, max_length=100)


class MenuEdit(MenuCreate, Change):
    pass
