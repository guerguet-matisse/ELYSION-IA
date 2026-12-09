from datetime import datetime, timedelta, timezone
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import AuthSession, User
from app.security.ratelimit import enforce
from app.security.sessions import aware, now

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


def create_token(user: User, session_id: str, s: Settings) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=s.access_token_minutes)
    return jwt.encode({"sub": user.id, "tid": user.tenant_id, "sid": session_id, "exp": exp},
                      s.secret_key.get_secret_value(), ALGO)


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db),
                 s: Settings = Depends(get_settings)) -> User:
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "Non authentifié")
    if not cred:
        raise err
    try:
        p = jwt.decode(cred.credentials, s.secret_key.get_secret_value(), algorithms=[ALGO])
        sid, uid, tid = p["sid"], p["sub"], p["tid"]
    except (jwt.PyJWTError, KeyError):
        raise err
    sess = db.get(AuthSession, sid)
    if not sess or sess.user_id != uid or sess.tenant_id != tid or sess.revoked_at or aware(sess.expires_at) < now():
        raise err  # session révoquée : effet immédiat, même avec un jeton encore valide
    u = db.scalar(select(User).where(User.id == uid, User.tenant_id == tid))
    if not u or not u.is_active:
        raise err
    enforce(f"api:{u.id}", s.api_rate_per_min)
    u.session_id = sid  # attribut non persisté
    return u
