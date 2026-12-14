from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    tenant: str
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str | None = None
    token_type: str = "bearer"
    expires_in: int = 900
    mfa_required: bool = False  # mot de passe correct : code à 6 chiffres attendu (POST /auth/mfa)
    mfa_setup: bool = False  # double authentification obligatoire mais pas encore configurée
    mfa_token: str | None = None
    recovery_codes: list[str] | None = None


class MfaLoginIn(BaseModel):
    mfa_token: str = Field(max_length=2000)
    code: str = Field(min_length=6, max_length=20)


class MfaSetupIn(BaseModel):
    mfa_token: str | None = Field(None, max_length=2000)


class MfaCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    mfa_token: str | None = Field(None, max_length=2000)


class MfaDisableIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)
    password: str | None = Field(None, max_length=500)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    tenant_id: str
    roles: list[str]
    permissions: list[str] = []
    mfa_enabled: bool = False


class PasswordChange(BaseModel):
    current_password: str
    new_password: str
