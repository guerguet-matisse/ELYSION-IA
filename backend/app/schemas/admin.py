from datetime import datetime
from pydantic import BaseModel, Field


class UserAdminOut(BaseModel):
    id: str
    email: str
    full_name: str
    is_active: bool
    roles: list[str]
    auth: str  # local | ldap | sso
    locked: bool
    created_at: datetime
    mfa: bool = False


class UserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    full_name: str = Field("", max_length=200)
    password: str
    roles: list[str] = []


class UserPatch(BaseModel):
    full_name: str | None = Field(None, max_length=200)
    is_active: bool | None = None
    roles: list[str] | None = None
    unlock: bool | None = None


class PasswordReset(BaseModel):
    password: str


class RoleOut(BaseModel):
    id: str
    name: str
    permissions: list[str]
    user_count: int
    system: bool


class RoleIn(BaseModel):
    name: str = Field(min_length=2, max_length=50, pattern=r"^[\w\-]+$")
    permissions: list[str] = []


class RolePatch(BaseModel):
    permissions: list[str]


class AuditOut(BaseModel):
    id: str
    created_at: datetime
    user_id: str | None
    user_email: str | None
    action: str
    resource: str
    ip: str | None
    detail: dict
