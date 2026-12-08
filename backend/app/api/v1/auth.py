from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import AuditLog, Tenant, User
from app.schemas.auth import LoginIn, TokenOut, UserOut
from app.security.acl import user_permissions
from app.security.auth import create_token, current_user, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
_DUMMY = hash_password("dummy-timing-equalizer")


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, req: Request, db: Session = Depends(get_db)):
    t = db.scalar(select(Tenant).where(Tenant.name == body.tenant, Tenant.is_active))
    u = db.scalar(select(User).where(User.tenant_id == t.id, User.email == body.email.lower())) if t else None
    ok = verify_password(body.password, u.password_hash if u else _DUMMY) and u is not None and u.is_active
    if t:
        db.add(AuditLog(tenant_id=t.id, user_id=u.id if u else None, action="login.ok" if ok else "login.fail",
                        resource=body.email.lower(), ip=req.client.host if req.client else None))
        db.commit()
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identifiants invalides")
    return TokenOut(access_token=create_token(u))


@router.get("/me", response_model=UserOut)
def me(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return UserOut(id=u.id, email=u.email, full_name=u.full_name, tenant_id=u.tenant_id, roles=[r.name for r in u.roles],
                   permissions=sorted(user_permissions(db, u)))
