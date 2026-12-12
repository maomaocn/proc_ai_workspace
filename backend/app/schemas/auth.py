import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["EMPLOYEE", "APPROVER", "PROCUREMENT", "ADMIN", "TECH_ADMIN", "SUPER_ADMIN"]


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    remember: bool = False


class DepartmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str


class UserRead(BaseModel):
    is_delete: bool = False
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    manager_id: uuid.UUID | None = None
    department: DepartmentRead
    roles: list[str]
    account_type: Literal["employee", "admin", "super_admin"] = "employee"
    nickname: str = ""
    permissions: list[str] = Field(default_factory=list)
    version: int = 1
    is_active: bool
    can_manage_knowledge_categories: bool = False
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: UserRead


class UserCreate(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_.-]{2,63}$")
    password: str = Field(min_length=12, max_length=128)
    department_id: uuid.UUID
    roles: set[Role] = Field(min_length=1)


class PasswordRecoveryRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)


class PasswordResetInput(PasswordRecoveryRequest):
    reset_code: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class PasswordResetDecision(BaseModel):
    action: Literal["ISSUE", "REJECT"]
    identity_verified: bool = False
    comment: str = Field(min_length=2, max_length=1000)


class PasswordResetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    user_id: uuid.UUID | None
    username: str
    status: str
    expires_at: datetime
    created_at: datetime
    review_comment: str | None
    reviewer_id: uuid.UUID | None


class PasswordResetIssued(BaseModel):
    request: PasswordResetRead
    reset_code: str | None = None


class CategoryManagementGrant(BaseModel):
    allowed: bool
