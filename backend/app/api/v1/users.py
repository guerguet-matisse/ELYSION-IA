from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import AuditLog, Permission, Role, User, UserRole
from app.schemas.admin import (AuditOut, PasswordReset, RoleIn, RoleOut, RolePatch, UserAdminOut, UserCreate, UserPatch)
from app.security import audit
from app.security.acl import require_perm
from app.security.auth import hash_password
from app.security.passwords import validate_password
from app.security.ratelimit import client_ip
from app.security.sessions import aware, now, revoke_user_sessions

router = APIRouter(prefix="/admin", tags=["admin"])
PERMS = ["chat:use", "docs:read", "emails:read", "audit:read", "admin:users"]  # admin:* : rôle système « admin » seul
manage = require_perm("admin:users")
can_audit = require_perm("audit:read")


def _users(db, tid) -> list[User]:
    return list(db.scalars(select(User).where(User.tenant_id == tid).order_by(User.email)))


def _user(db, actor: User, uid: str) -> User:
    u = db.scalar(select(User).where(User.id == uid, User.tenant_id == actor.tenant_id))
    if not u:
        raise HTTPException(404, "Utilisateur introuvable")
    return u


def _is_admin(u: User) -> bool:
    return any(r.name == "admin" for r in u.roles)


def _last_admin(db, target: User) -> bool:
    return _is_admin(target) and target.is_active and \
        sum(1 for x in _users(db, target.tenant_id) if x.is_active and _is_admin(x)) <= 1


def _out(u: User) -> UserAdminOut:
    return UserAdminOut(id=u.id, email=u.email, full_name=u.full_name, is_active=u.is_active,
                        roles=sorted(r.name for r in u.roles), auth="ldap" if u.external_id else ("sso" if u.sso_subject and not u.password_hash else "local"),
                        locked=bool(u.locked_until and aware(u.locked_until) > now()), created_at=u.created_at,
                        mfa=bool(u.mfa_enabled_at))


def _pw(pw: str, s: Settings):
    try:
        validate_password(pw, s.password_min_length)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/permissions")
def permissions(_: User = Depends(manage)):
    return PERMS


@router.get("/users", response_model=list[UserAdminOut])
def list_users(db: Session = Depends(get_db), a: User = Depends(manage)):
    return [_out(u) for u in _users(db, a.tenant_id)]


@router.post("/users", response_model=UserAdminOut, status_code=201)
def create_user(b: UserCreate, req: Request, db: Session = Depends(get_db), a: User = Depends(manage),
                s: Settings = Depends(get_settings)):
    email = b.email.strip().lower()
    if db.scalar(select(User).where(User.tenant_id == a.tenant_id, User.email == email)):
        raise HTTPException(409, "Un utilisateur avec cet e-mail existe déjà")
    _pw(b.password, s)
    roles = _roles_by_name(db, a, b.roles)
    u = User(tenant_id=a.tenant_id, email=email, full_name=b.full_name, password_hash=hash_password(b.password),
             roles=roles)
    db.add(u); db.flush()
    audit.log(db, a.tenant_id, a.id, "user.create", email, client_ip(req, s.trust_proxy), {"roles": b.roles})
    db.commit()
    return _out(u)


def _roles_by_name(db, a: User, names: list[str]) -> list[Role]:
    found = {r.name: r for r in db.scalars(select(Role).where(Role.tenant_id == a.tenant_id, Role.name.in_(names)))}
    missing = sorted(set(names) - set(found))
    if missing:
        raise HTTPException(400, f"Rôle inconnu : {', '.join(missing)}")
    return [found[n] for n in dict.fromkeys(names)]


@router.patch("/users/{uid}", response_model=UserAdminOut)
def patch_user(uid: str, b: UserPatch, req: Request, db: Session = Depends(get_db), a: User = Depends(manage),
               s: Settings = Depends(get_settings)):
    t = _user(db, a, uid)
    changed = {}
    if b.is_active is not None and b.is_active != t.is_active:
        if not b.is_active:
            if t.id == a.id:
                raise HTTPException(409, "Vous ne pouvez pas désactiver votre propre compte")
            if _last_admin(db, t):
                raise HTTPException(409, "Impossible : dernier administrateur actif")
            revoke_user_sessions(db, t.id)
        t.is_active = b.is_active; changed["is_active"] = b.is_active
    if b.roles is not None:
        if t.external_id:
            raise HTTPException(409, "Rôles gérés par l'annuaire (groupes LDAP)")
        new = _roles_by_name(db, a, b.roles)
        if _is_admin(t) and "admin" not in {r.name for r in new} and _last_admin(db, t):
            raise HTTPException(409, "Impossible : dernier administrateur actif")
        t.roles = new; changed["roles"] = b.roles
    if b.full_name is not None:
        t.full_name = b.full_name; changed["full_name"] = True
    if b.unlock:
        t.failed_logins, t.locked_until = 0, None; changed["unlock"] = True
    audit.log(db, a.tenant_id, a.id, "user.update", t.email, client_ip(req, s.trust_proxy), changed)
    db.commit()
    return _out(t)


@router.post("/users/{uid}/reset-password", status_code=204)
def reset_password(uid: str, b: PasswordReset, req: Request, db: Session = Depends(get_db), a: User = Depends(manage),
                   s: Settings = Depends(get_settings)):
    t = _user(db, a, uid)
    if t.external_id:
        raise HTTPException(409, "Compte géré par l'annuaire")
    _pw(b.password, s)
    t.password_hash, t.failed_logins, t.locked_until = hash_password(b.password), 0, None
    revoke_user_sessions(db, t.id)
    audit.log(db, a.tenant_id, a.id, "user.reset_password", t.email, client_ip(req, s.trust_proxy))
    db.commit()


@router.post("/users/{uid}/mfa-reset", status_code=204)
def reset_mfa(uid: str, req: Request, db: Session = Depends(get_db), a: User = Depends(manage),
              s: Settings = Depends(get_settings)):
    """Téléphone perdu : l'administrateur efface la double authentification ; l'utilisateur la reconfigure."""
    t = _user(db, a, uid)
    t.mfa_secret, t.mfa_enabled_at, t.mfa_last_step, t.mfa_recovery = None, None, None, []
    revoke_user_sessions(db, t.id)
    audit.log(db, a.tenant_id, a.id, "user.mfa_reset", t.email, client_ip(req, s.trust_proxy))
    db.commit()


def _rout(db, r: Role) -> RoleOut:
    perms = sorted(db.scalars(select(Permission.code).where(Permission.role_id == r.id)))
    n = db.scalar(select(func.count()).select_from(UserRole).where(UserRole.role_id == r.id))
    return RoleOut(id=r.id, name=r.name, permissions=perms, user_count=n or 0, system=r.name == "admin")


def _check_perms(perms: list[str]) -> list[str]:
    bad = sorted(set(perms) - set(PERMS))
    if bad:
        raise HTTPException(400, f"Permission inconnue ou réservée : {', '.join(bad)}")
    return sorted(set(perms))


def _role(db, a: User, rid: str) -> Role:
    r = db.scalar(select(Role).where(Role.id == rid, Role.tenant_id == a.tenant_id))
    if not r:
        raise HTTPException(404, "Rôle introuvable")
    return r


@router.get("/roles", response_model=list[RoleOut])
def list_roles(db: Session = Depends(get_db), a: User = Depends(manage)):
    return [_rout(db, r) for r in db.scalars(select(Role).where(Role.tenant_id == a.tenant_id).order_by(Role.name))]


@router.post("/roles", response_model=RoleOut, status_code=201)
def create_role(b: RoleIn, req: Request, db: Session = Depends(get_db), a: User = Depends(manage),
                s: Settings = Depends(get_settings)):
    if db.scalar(select(Role).where(Role.tenant_id == a.tenant_id, Role.name == b.name)):
        raise HTTPException(409, "Ce rôle existe déjà")
    perms = _check_perms(b.permissions)
    r = Role(tenant_id=a.tenant_id, name=b.name); db.add(r); db.flush()
    db.add_all(Permission(role_id=r.id, code=c) for c in perms)
    audit.log(db, a.tenant_id, a.id, "role.create", b.name, client_ip(req, s.trust_proxy), {"permissions": perms})
    db.commit()
    return _rout(db, r)


@router.put("/roles/{rid}", response_model=RoleOut)
def update_role(rid: str, b: RolePatch, req: Request, db: Session = Depends(get_db), a: User = Depends(manage),
                s: Settings = Depends(get_settings)):
    r = _role(db, a, rid)
    if r.name == "admin":
        raise HTTPException(400, "Rôle système non modifiable")
    perms = _check_perms(b.permissions)
    for p in db.scalars(select(Permission).where(Permission.role_id == r.id)):
        db.delete(p)
    db.flush()
    db.add_all(Permission(role_id=r.id, code=c) for c in perms)  # effet immédiat : les droits sont lus à chaque requête
    audit.log(db, a.tenant_id, a.id, "role.update", r.name, client_ip(req, s.trust_proxy), {"permissions": perms})
    db.commit()
    return _rout(db, r)


@router.delete("/roles/{rid}", status_code=204)
def delete_role(rid: str, req: Request, db: Session = Depends(get_db), a: User = Depends(manage),
                s: Settings = Depends(get_settings)):
    r = _role(db, a, rid)
    if r.name == "admin":
        raise HTTPException(400, "Rôle système non supprimable")
    if _rout(db, r).user_count:
        raise HTTPException(409, "Rôle encore attribué à des utilisateurs")
    for p in db.scalars(select(Permission).where(Permission.role_id == r.id)):
        db.delete(p)
    db.delete(r)
    audit.log(db, a.tenant_id, a.id, "role.delete", r.name, client_ip(req, s.trust_proxy))
    db.commit()


@router.get("/audit", response_model=list[AuditOut])
def audit_log(action: str | None = Query(None, max_length=100), user_id: str | None = None,
              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
              db: Session = Depends(get_db), a: User = Depends(can_audit)):
    q = select(AuditLog).where(AuditLog.tenant_id == a.tenant_id)
    if action:
        q = q.where(AuditLog.action.startswith(action))
    if user_id:
        q = q.where(AuditLog.user_id == user_id)
    rows = db.scalars(q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit).offset(offset)).all()
    emails = {u.id: u.email for u in _users(db, a.tenant_id)}
    return [AuditOut(id=r.id, created_at=r.created_at, user_id=r.user_id, user_email=emails.get(r.user_id), action=r.action,
                     resource=r.resource, ip=r.ip, detail=r.detail) for r in rows]
