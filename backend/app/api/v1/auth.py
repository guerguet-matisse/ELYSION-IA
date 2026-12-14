import hashlib
import secrets
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.models import AuthSession, Tenant, User
from fastapi.security import HTTPAuthorizationCredentials
from app.schemas.auth import LoginIn, MfaCodeIn, MfaDisableIn, MfaLoginIn, MfaSetupIn, PasswordChange, TokenOut, UserOut
from app.security import mfa
from app.security import audit
from app.security.acl import user_permissions
from app.security.auth import create_token, current_user, hash_password, verify_password
from app.security.ldap_auth import LdapError, ldap_authenticate, sync_user
from app.security.passwords import validate_password
from app.security.ratelimit import client_ip, enforce
from app.security.sessions import aware, now, revoke_user_sessions

router = APIRouter(prefix="/auth", tags=["auth"])
_DUMMY = hash_password("dummy-timing-equalizer")
COOKIE = "elysion_refresh"
GRACE_S = 10  # tolérance : deux requêtes de rafraîchissement simultanées (onglets multiples)


def _h(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def _set_cookie(resp: Response, token: str, s: Settings):
    resp.set_cookie(COOKIE, token, max_age=s.refresh_days * 86400, httponly=True, secure=s.cookie_secure,
                    samesite="strict", path="/api/v1/auth")


def _csrf(req: Request):
    if req.headers.get("x-requested-with") != "elysion":  # en-tête personnalisé : bloque les requêtes inter-sites
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requête refusée")


def _issue(db: Session, u: User, req: Request, resp: Response, s: Settings, sess: AuthSession | None = None) -> TokenOut:
    tok = secrets.token_urlsafe(48)
    if sess is None:
        sess = AuthSession(tenant_id=u.tenant_id, user_id=u.id, refresh_hash=_h(tok),
                           expires_at=now() + timedelta(days=s.refresh_days), ip=client_ip(req, s.trust_proxy),
                           user_agent=(req.headers.get("user-agent") or "")[:200])
        db.add(sess)
    else:
        sess.prev_refresh_hash, sess.refresh_hash, sess.rotated_at = sess.refresh_hash, _h(tok), now()
        sess.expires_at = now() + timedelta(days=s.refresh_days)
    sess.last_used_at = now()
    db.flush()
    _set_cookie(resp, tok, s)
    return TokenOut(access_token=create_token(u, sess.id, s), expires_in=s.access_token_minutes * 60)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, req: Request, resp: Response, db: Session = Depends(get_db),
          s: Settings = Depends(get_settings)):
    ip = client_ip(req, s.trust_proxy)
    enforce(f"login:{ip}", s.login_rate_per_min)
    email = body.email.strip().lower()
    t = db.scalar(select(Tenant).where(Tenant.name == body.tenant, Tenant.is_active))
    u = db.scalar(select(User).where(User.tenant_id == t.id, User.email == email)) if t else None
    locked = bool(u and u.locked_until and aware(u.locked_until) > now())
    local = bool(u and u.password_hash)
    ok = verify_password(body.password, u.password_hash if local else _DUMMY) and local and not locked
    ldap_used = False
    if not ok and not locked and t and s.ldap_url and t.name == s.ldap_tenant and not local:
        try:
            res = ldap_authenticate(s, email, body.password)
        except LdapError as e:
            audit.log(db, t.id, None, "login.ldap_error", email, ip, {"err": str(e)}); db.commit()
            res = None
        if res and (u is None or u.is_active):
            u, ok, ldap_used = sync_user(db, t, res, s), True, True
    if ok and u.is_active:
        if u.mfa_enabled_at or s.mfa_required:  # mot de passe correct : second facteur avant toute session
            pur = "mfa" if u.mfa_enabled_at else "mfa_setup"
            audit.log(db, t.id, u.id, "login.mfa_challenge" if pur == "mfa" else "login.mfa_setup", email, ip)
            db.commit()
            tok = mfa.challenge_token(u.id, t.id, pur, u.password_hash, s)
            return TokenOut(mfa_required=pur == "mfa", mfa_setup=pur == "mfa_setup", mfa_token=tok)
        u.failed_logins, u.locked_until = 0, None
        out = _issue(db, u, req, resp, s)
        audit.log(db, t.id, u.id, "login.ok", email, ip, {"ldap": ldap_used})
        db.commit()
        return out
    if t:
        if u and local and not locked:
            u.failed_logins += 1
            if u.failed_logins >= s.max_failed_logins:
                u.failed_logins, u.locked_until = 0, now() + timedelta(minutes=s.lockout_minutes)
                audit.log(db, t.id, u.id, "login.locked", email, ip)
        audit.log(db, t.id, u.id if u else None, "login.blocked" if locked else "login.fail", email, ip)
        db.commit()
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Identifiants invalides")  # message unique : pas d'énumération


def _fail(resp_detail: str = "Session expirée") -> JSONResponse:
    r = JSONResponse(status_code=401, content={"detail": resp_detail})
    r.delete_cookie(COOKIE, path="/api/v1/auth")
    return r


@router.post("/refresh", response_model=TokenOut)
def refresh(req: Request, resp: Response, db: Session = Depends(get_db), s: Settings = Depends(get_settings)):
    _csrf(req)
    ip = client_ip(req, s.trust_proxy)
    enforce(f"refresh:{ip}", 60)
    tok = req.cookies.get(COOKIE)
    if not tok:
        return _fail()
    h = _h(tok)
    sess = db.scalar(select(AuthSession).where(or_(AuthSession.refresh_hash == h, AuthSession.prev_refresh_hash == h)))
    if not sess or sess.revoked_at:
        return _fail()
    t = now()
    if aware(sess.expires_at) < t or aware(sess.created_at) + timedelta(days=s.session_max_days) < t:
        return _fail()
    u = db.get(User, sess.user_id)
    if not u or not u.is_active:
        sess.revoked_at = t; db.commit()
        return _fail()
    if sess.refresh_hash == h:
        out = _issue(db, u, req, resp, s, sess)
        db.commit()
        return out
    if sess.rotated_at and (t - aware(sess.rotated_at)).total_seconds() <= GRACE_S:  # course légitime entre onglets
        return TokenOut(access_token=create_token(u, sess.id, s), expires_in=s.access_token_minutes * 60)
    sess.revoked_at = t  # ancien jeton rejoué : vol probable → session révoquée
    audit.log(db, u.tenant_id, u.id, "refresh.reuse", sess.id, ip)
    db.commit()
    return _fail()


@router.post("/logout", status_code=204)
def logout(req: Request, db: Session = Depends(get_db)):
    _csrf(req)
    tok = req.cookies.get(COOKIE)
    if tok:
        h = _h(tok)
        sess = db.scalar(select(AuthSession).where(or_(AuthSession.refresh_hash == h, AuthSession.prev_refresh_hash == h)))
        if sess and not sess.revoked_at:
            sess.revoked_at = now()
            audit.log(db, sess.tenant_id, sess.user_id, "logout", sess.id, client_ip(req))
            db.commit()
    r = Response(status_code=204)
    r.delete_cookie(COOKIE, path="/api/v1/auth")
    return r


@router.get("/me", response_model=UserOut)
def me(u: User = Depends(current_user), db: Session = Depends(get_db)):
    return UserOut(id=u.id, email=u.email, full_name=u.full_name, tenant_id=u.tenant_id,
                   roles=[r.name for r in u.roles], permissions=sorted(user_permissions(db, u)),
                   mfa_enabled=bool(u.mfa_enabled_at))


@router.post("/change-password", status_code=204)
def change_password(b: PasswordChange, req: Request, db: Session = Depends(get_db), u: User = Depends(current_user),
                    s: Settings = Depends(get_settings)):
    if not u.password_hash:
        raise HTTPException(400, "Compte géré par l'annuaire : changez le mot de passe dans l'annuaire")
    enforce(f"pw:{u.id}", 5, 300)
    if not verify_password(b.current_password, u.password_hash):
        audit.log(db, u.tenant_id, u.id, "password.change_fail", ip=client_ip(req, s.trust_proxy)); db.commit()
        raise HTTPException(400, "Mot de passe actuel incorrect")
    try:
        validate_password(b.new_password, s.password_min_length)
    except ValueError as e:
        raise HTTPException(422, str(e))
    u.password_hash = hash_password(b.new_password)
    revoke_user_sessions(db, u.id, except_id=u.session_id)  # les autres appareils sont déconnectés
    audit.log(db, u.tenant_id, u.id, "password.change", ip=client_ip(req, s.trust_proxy))
    db.commit()


# ---------------- double authentification (TOTP) ----------------
def _bad(msg: str = "Étape expirée : reconnectez-vous"):
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, msg)


def _challenge_user(db: Session, token: str, purposes: tuple[str, ...], s: Settings) -> User:
    try:
        p = mfa.read_challenge(token, purposes, s)
    except mfa.MfaError as e:
        _bad(str(e))
    u = db.scalar(select(User).where(User.id == p["sub"], User.tenant_id == p["tid"]))
    if not u or not u.is_active or p.get("pv") != mfa.pw_version(u.password_hash):
        _bad()
    if u.locked_until and aware(u.locked_until) > now():
        _bad("Identifiants invalides")
    return u


def _actor(req: Request, db: Session, s: Settings, token: str | None) -> tuple[User, bool]:
    """Utilisateur connecté (jeton d'accès) ou en cours de connexion (jeton de configuration obligatoire)."""
    if token:
        return _challenge_user(db, token, ("mfa_setup",), s), True
    h = req.headers.get("authorization") or ""
    cred = HTTPAuthorizationCredentials(scheme="Bearer", credentials=h[7:]) if h.lower().startswith("bearer ") else None
    return current_user(cred, db, s), False


def _mfa_fail(db: Session, u: User, s: Settings, ip: str):
    u.failed_logins += 1  # compte aussi pour le verrouillage (mot de passe deviné ou volé)
    if u.failed_logins >= s.max_failed_logins:
        u.failed_logins, u.locked_until = 0, now() + timedelta(minutes=s.lockout_minutes)
        audit.log(db, u.tenant_id, u.id, "login.locked", u.email, ip)
    audit.log(db, u.tenant_id, u.id, "login.mfa_fail", u.email, ip)
    db.commit()
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Code invalide")


def _check_code(db: Session, u: User, code: str, s: Settings, recovery: bool = True) -> bool:
    try:
        secret = mfa.unseal(u.mfa_secret or "", s)
    except mfa.MfaError as e:
        raise HTTPException(409, str(e))
    st = mfa.verify(secret, code, u.mfa_last_step)
    if st is not None:
        u.mfa_last_step = st
        return True
    if recovery and u.mfa_enabled_at:
        rest = mfa.use_recovery(code, list(u.mfa_recovery or []), s)
        if rest is not None:
            u.mfa_recovery = rest
            audit.log(db, u.tenant_id, u.id, "mfa.recovery_used", u.email, None, {"left": len(rest)})
            return True
    return False


@router.post("/mfa", response_model=TokenOut)
def mfa_login(b: MfaLoginIn, req: Request, resp: Response, db: Session = Depends(get_db),
              s: Settings = Depends(get_settings)):
    ip = client_ip(req, s.trust_proxy)
    enforce(f"mfa-ip:{ip}", s.login_rate_per_min)
    u = _challenge_user(db, b.mfa_token, ("mfa",), s)
    enforce(f"mfa:{u.id}", 10)
    if not u.mfa_enabled_at or not _check_code(db, u, b.code, s):
        _mfa_fail(db, u, s, ip)
    u.failed_logins, u.locked_until = 0, None
    out = _issue(db, u, req, resp, s)
    audit.log(db, u.tenant_id, u.id, "login.ok", u.email, ip, {"mfa": True, "ldap": bool(u.external_id)})
    db.commit()
    return out


@router.get("/mfa")
def mfa_status(u: User = Depends(current_user), s: Settings = Depends(get_settings)):
    return {"enabled": bool(u.mfa_enabled_at), "required": s.mfa_required, "recovery_left": len(u.mfa_recovery or []),
            "available": bool(u.password_hash or u.external_id)}


@router.post("/mfa/setup")
def mfa_setup(b: MfaSetupIn, req: Request, db: Session = Depends(get_db), s: Settings = Depends(get_settings)):
    u, _ = _actor(req, db, s, b.mfa_token)
    enforce(f"mfa-setup:{u.id}", 10)
    if u.mfa_enabled_at:
        raise HTTPException(409, "Double authentification déjà active")
    if not (u.password_hash or u.external_id):
        raise HTTPException(400, "Compte SSO : la double authentification est gérée par votre fournisseur d'identité")
    secret = mfa.new_secret()
    u.mfa_secret, u.mfa_last_step = mfa.seal(secret, s), None  # en attente : actif seulement après un premier code valide
    db.commit()
    uri = mfa.otpauth_uri(secret, u.email, s.mfa_issuer)
    return {"secret": secret, "otpauth_uri": uri, "qr_svg": mfa.qr_svg(uri)}


@router.post("/mfa/enable", response_model=TokenOut)
def mfa_enable(b: MfaCodeIn, req: Request, resp: Response, db: Session = Depends(get_db),
               s: Settings = Depends(get_settings)):
    ip = client_ip(req, s.trust_proxy)
    u, via_login = _actor(req, db, s, b.mfa_token)
    enforce(f"mfa:{u.id}", 10)
    if u.mfa_enabled_at:
        raise HTTPException(409, "Double authentification déjà active")
    if not u.mfa_secret:
        raise HTTPException(400, "Commencez par scanner le QR code")
    if not _check_code(db, u, b.code, s, recovery=False):
        if via_login:
            _mfa_fail(db, u, s, ip)
        raise HTTPException(400, "Code invalide : vérifiez l'heure du téléphone")
    codes, hashes = mfa.new_recovery(s)
    u.mfa_enabled_at, u.mfa_recovery = now(), hashes
    audit.log(db, u.tenant_id, u.id, "mfa.enable", u.email, ip)
    if via_login:  # configuration imposée à la connexion : la session s'ouvre maintenant
        u.failed_logins, u.locked_until = 0, None
        out = _issue(db, u, req, resp, s)
        audit.log(db, u.tenant_id, u.id, "login.ok", u.email, ip, {"mfa": True, "ldap": bool(u.external_id)})
        out.recovery_codes = codes
    else:
        revoke_user_sessions(db, u.id, except_id=u.session_id)  # autres appareils : reconnexion avec le code
        out = TokenOut(recovery_codes=codes)
    db.commit()
    return out


@router.post("/mfa/recovery-codes")
def mfa_new_codes(b: MfaCodeIn, req: Request, db: Session = Depends(get_db), u: User = Depends(current_user),
                  s: Settings = Depends(get_settings)):
    enforce(f"mfa:{u.id}", 10)
    if not u.mfa_enabled_at:
        raise HTTPException(400, "Double authentification inactive")
    if not _check_code(db, u, b.code, s, recovery=False):
        db.commit()
        raise HTTPException(400, "Code invalide")
    codes, u.mfa_recovery = mfa.new_recovery(s)
    audit.log(db, u.tenant_id, u.id, "mfa.recovery_regenerated", u.email, client_ip(req, s.trust_proxy))
    db.commit()
    return {"recovery_codes": codes}


@router.post("/mfa/disable", status_code=204)
def mfa_disable(b: MfaDisableIn, req: Request, db: Session = Depends(get_db), u: User = Depends(current_user),
                s: Settings = Depends(get_settings)):
    enforce(f"mfa:{u.id}", 10)
    if not u.mfa_enabled_at:
        raise HTTPException(400, "Double authentification inactive")
    if s.mfa_required:
        raise HTTPException(403, "La double authentification est obligatoire dans votre entreprise")
    if u.password_hash and not verify_password(b.password or "", u.password_hash):
        raise HTTPException(400, "Mot de passe incorrect")
    if not _check_code(db, u, b.code, s):
        db.commit()
        raise HTTPException(400, "Code invalide")
    u.mfa_secret, u.mfa_enabled_at, u.mfa_last_step, u.mfa_recovery = None, None, None, []
    audit.log(db, u.tenant_id, u.id, "mfa.disable", u.email, client_ip(req, s.trust_proxy))
    db.commit()
