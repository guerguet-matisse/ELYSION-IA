from pydantic import BaseModel


class LoginIn(BaseModel):
    tenant: str
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 900


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    tenant_id: str
    roles: list[str]
    permissions: list[str] = []


class PasswordChange(BaseModel):
    current_password: str
    new_password: str
