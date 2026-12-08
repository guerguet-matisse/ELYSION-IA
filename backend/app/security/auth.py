from datetime import datetime, timedelta, timezone
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.database.session import get_db
from app.models import User

_ph = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)
ALGO = "HS256"


def hash_password(p: str) -> str:
    return _ph.hash(p)


def verify_password(p: str, h: str | None) -> bool:
    if not h:
        return False
    try:
        return _ph.verify(h, p)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_token(user: User) -> str:
    s = get_settings()
    exp = datetime.now(timezone.utc) + timedelta(minutes=s.access_token_minutes)
    return jwt.encode({"sub": user.id, "tid": user.tenant_id, "exp": exp}, s.secret_key.get_secret_value(), ALGO)


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)) -> User:
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "Non authentifié")
    if not cred:
        raise err
    try:
        p = jwt.decode(cred.credentials, get_settings().secret_key.get_secret_value(), algorithms=[ALGO])
    except jwt.PyJWTError:
        raise err
    u = db.scalar(select(User).where(User.id == p["sub"], User.tenant_id == p["tid"]))
    if not u or not u.is_active:
        raise err
    return u
