from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.models import Permission, User
from app.security import audit
from app.security.auth import current_user


def user_permissions(db: Session, u: User) -> set[str]:
    ids = [r.id for r in u.roles]
    if not ids:
        return set()
    return set(db.scalars(select(Permission.code).where(Permission.role_id.in_(ids))).all())


def require_perm(code: str):
    def dep(db: Session = Depends(get_db), u: User = Depends(current_user)) -> User:
        perms = user_permissions(db, u)
        if "admin:*" not in perms and code not in perms:
            audit.log(db, u.tenant_id, u.id, "access.denied", code)
            db.commit()
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Permission insuffisante")
        return u
    return dep


def acl_allows(u: User, acl: list[str] | None) -> bool:
    """Principals: user:<id>, role:<nom>, mail:<adresse>, tenant:* . ACL vide = personne (refus par défaut)."""
    if not acl:
        return False
    mine = {f"user:{u.id}", "tenant:*", f"mail:{u.email.lower()}"} | {f"role:{r.name}" for r in u.roles}
    return bool(mine & set(acl))
