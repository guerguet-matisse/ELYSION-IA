from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.api.v1.auth import _issue
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import Role, Tenant, User
from app.security import audit, oidc
from app.security.ratelimit import client_ip, enforce

router = APIRouter(prefix="/auth/oidc", tags=["auth"])
COOKIE = "elysion_oidc"
PATH = "/api/v1/auth/oidc"


def _on(s: Settings):
    if not s.oidc_enabled():
        raise HTTPException(404, "Connexion unique non configurée")


@router.get("/config")
def config(s: Settings = Depends(get_settings)):
    return {"enabled": s.oidc_enabled(), "label": s.oidc_label if s.oidc_enabled() else "", "tenant": s.oidc_tenant if s.oidc_enabled() else ""}


def _back(error: str | None = None) -> RedirectResponse:
    r = RedirectResponse("/login?sso_error=" + error if error else "/", status_code=303)
    r.delete_cookie(COOKIE, path=PATH)  # état à usage unique
    return r


@router.get("/start")
def start(req: Request, s: Settings = Depends(get_settings), http: httpx.Client = Depends(oidc.http_client)):
    _on(s)
    enforce(f"oidc:{client_ip(req, s.trust_proxy)}", 30)
    try:
        meta = oidc.metadata(s, http)
    except oidc.OidcError as e:
        return _back(e.code)
    cookie, p = oidc.new_state(s)
    r = RedirectResponse(oidc.authorize_url(s, meta, p), status_code=302)
    # SameSite=Lax : le retour du fournisseur est une navigation venant d'un autre site (Strict bloquerait le cookie)
    r.set_cookie(COOKIE, cookie, max_age=oidc.STATE_TTL, httponly=True, secure=s.cookie_secure, samesite="lax", path=PATH)
    return r


def _user(db: Session, s: Settings, t: Tenant, sub: str, email: str, name: str) -> tuple[User, bool]:
    u = db.scalar(select(User).where(User.tenant_id == t.id, User.sso_subject == sub))
    if u:
        return u, False
    u = db.scalar(select(User).where(User.tenant_id == t.id, User.email == email))
    if u:
        if u.sso_subject and u.sso_subject != sub:  # compte déjà lié à une autre identité : jamais de prise de contrôle
            raise oidc.OidcError("conflict", "compte lié à une autre identité")
        u.sso_subject = sub  # première connexion : liaison par l'e-mail (annuaire unique et fixé par l'émetteur)
        return u, False
    if not s.oidc_auto_create:
        raise oidc.OidcError("unknown_user", "aucun compte ELYSION pour cette adresse")
    role = db.scalar(select(Role).where(Role.tenant_id == t.id, Role.name == s.oidc_default_role))
    u = User(tenant_id=t.id, email=email, full_name=name, sso_subject=sub, roles=[role] if role else [])
    db.add(u); db.flush()
    return u, True


@router.get("/callback")
def callback(req: Request, code: str | None = None, state: str | None = None, error: str | None = None,
             db: Session = Depends(get_db), s: Settings = Depends(get_settings), http: httpx.Client = Depends(oidc.http_client)):
    _on(s)
    ip = client_ip(req, s.trust_proxy)
    enforce(f"oidc:{ip}", 30)
    t = db.scalar(select(Tenant).where(Tenant.name == s.oidc_tenant, Tenant.is_active))
    email = ""
    try:
        if not t:
            raise oidc.OidcError("config", f"entreprise « {s.oidc_tenant} » introuvable")
        p = oidc.read_state(s, req.cookies.get(COOKIE), state)  # avant tout : la réponse doit venir de NOTRE demande
        if error or not code:
            raise oidc.OidcError("denied", f"refus du fournisseur : {error}")
        meta = oidc.metadata(s, http)
        claims = oidc.verify(s, http, meta, oidc.exchange(s, http, meta, code, p["verifier"]), p["nonce"])
        sub, email, name = oidc.identity(s, claims)
        u, created = _user(db, s, t, sub, email, name)
        if not u.is_active:
            raise oidc.OidcError("disabled", "compte désactivé")
    except oidc.OidcError as e:
        db.rollback()
        if t:
            audit.log(db, t.id, None, "login.sso_fail", email, ip, {"reason": e.code, "detail": str(e)[:200]}); db.commit()
        return _back(e.code)
    r = _back()
    _issue(db, u, req, r, s)  # même session que la connexion par mot de passe (cookie de rafraîchissement)
    if created:
        audit.log(db, t.id, u.id, "user.sso_created", email, ip)
    audit.log(db, t.id, u.id, "login.ok", email, ip, {"sso": True})
    db.commit()
    return r
