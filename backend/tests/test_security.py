import re
from datetime import timedelta
import pytest
from fakes import FakeEmbedder, FakeLLM
from ldap3 import MOCK_SYNC, Connection, Server
from app.cli import create_tenant
from app.core.config import Settings, get_settings
from app.models import AuditLog, AuthSession, Permission, Role, Tenant, User
from app.security.auth import hash_password
from app.security.ldap_auth import LdapError, LdapResult, ldap_authenticate, sync_user
from app.security.sessions import now
from app.services.ai.embeddings import get_embedder
from app.services.ai.registry import get_provider

KEY = "k" * 40
PW = "S3cret!pass"
H = {"X-Requested-With": "elysion"}


@pytest.fixture
def sec(client, db):
    def make(**kw):
        client.app.dependency_overrides[get_settings] = lambda: Settings(secret_key=KEY, **kw)
        client.app.dependency_overrides[get_provider] = lambda: FakeLLM("ok")
        client.app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
        if not db.query(Tenant).count():
            create_tenant(db, "Acme", "a@acme.fr", PW)
        return client
    return make


def login(c, email="a@acme.fr", pw=PW, tenant="Acme"):
    return c.post("/api/v1/auth/login", json={"tenant": tenant, "email": email, "password": pw})


def auth(c, email="a@acme.fr", pw=PW, tenant="Acme"):
    r = login(c, email, pw, tenant)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def add_user(db, email, role, perms=(), tenant="Acme", pw=PW):
    t = db.query(Tenant).filter_by(name=tenant).one()
    r = db.query(Role).filter_by(tenant_id=t.id, name=role).first()
    if not r:
        r = Role(tenant_id=t.id, name=role); db.add(r); db.flush()
        for p in perms: db.add(Permission(role_id=r.id, code=p))
    u = User(tenant_id=t.id, email=email, password_hash=hash_password(pw), roles=[r]); db.add(u); db.commit()
    return u


def actions(db):
    return [a.action for a in db.query(AuditLog).order_by(AuditLog.created_at, AuditLog.id)]


# ---------- sessions ----------
def test_cookie_flags_and_headers(sec):
    c = sec()
    r = login(c)
    sc = r.headers["set-cookie"].lower()
    assert "elysion_refresh=" in sc and "httponly" in sc and "samesite=strict" in sc and "path=/api/v1/auth" in sc
    assert "secure" not in sc and "elysion_refresh" not in r.text and r.json()["expires_in"] == 900
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store" and "strict-transport-security" not in r.headers
    r2 = login(sec(cookie_secure=True))
    assert "secure" in r2.headers["set-cookie"].lower()


def test_hsts_when_secure(monkeypatch):
    from fastapi.testclient import TestClient
    from app.core import config
    from app.main import create_app
    monkeypatch.setenv("ELYSION_COOKIE_SECURE", "true"); config.get_settings.cache_clear()
    r = TestClient(create_app()).get("/api/v1/health")
    config.get_settings.cache_clear()
    assert "max-age=31536000" in r.headers["strict-transport-security"]


def test_prod_requires_secure_cookie(monkeypatch):
    from app.core import config
    config.get_settings.cache_clear()
    monkeypatch.setenv("ELYSION_SECRET_KEY", "z" * 40); monkeypatch.setenv("ELYSION_ENV", "prod")
    with pytest.raises(RuntimeError):
        config.get_settings()
    monkeypatch.setenv("ELYSION_COOKIE_SECURE", "true")
    config.get_settings.cache_clear()
    assert config.get_settings().cookie_secure
    config.get_settings.cache_clear()


def test_refresh_rotation_csrf_and_reuse_detection(sec, db):
    c = sec(); login(c)
    c1 = c.cookies.get("elysion_refresh")
    assert c.post("/api/v1/auth/refresh").status_code == 403  # sans en-tête anti-CSRF
    r = c.post("/api/v1/auth/refresh", headers=H)
    assert r.status_code == 200
    c2 = c.cookies.get("elysion_refresh")
    assert c2 != c1
    assert c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).status_code == 200
    # course légitime (< 10 s) : jeton précédent accepté, sans rotation
    c.cookies.clear(); c.cookies.set("elysion_refresh", c1, path="/api/v1/auth")
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 200
    # rejeu tardif de l'ancien jeton = vol probable → session révoquée
    s_ = db.query(AuthSession).one(); s_.rotated_at = now() - timedelta(minutes=5); db.commit()
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    assert "refresh.reuse" in actions(db)
    c.cookies.clear(); c.cookies.set("elysion_refresh", c2, path="/api/v1/auth")  # même le jeton courant est mort
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    assert db.query(AuthSession).one().revoked_at is not None


def test_logout_revokes_immediately(sec, db):
    c = sec(); h = auth(c)
    assert c.post("/api/v1/auth/logout").status_code == 403
    assert c.post("/api/v1/auth/logout", headers=H).status_code == 204
    assert c.get("/api/v1/auth/me", headers=h).status_code == 401  # le jeton d'accès, encore valide, est refusé
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    assert "logout" in actions(db)


def test_expired_and_absolute_session(sec, db):
    c = sec(); h = auth(c)
    s_ = db.query(AuthSession).one()
    s_.created_at = now() - timedelta(days=31); db.commit()  # durée absolue dépassée
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    s_.created_at, s_.revoked_at = now(), None; s_.expires_at = now() - timedelta(seconds=1); db.commit()
    assert c.get("/api/v1/auth/me", headers=h).status_code == 401


def test_no_cookie_and_tampered_token(sec):
    c = sec()
    assert c.post("/api/v1/auth/refresh", headers=H).status_code == 401
    assert c.get("/api/v1/auth/me", headers={"Authorization": "Bearer abc.def.ghi"}).status_code == 401


def test_change_password(sec, db):
    c = sec(); h1 = auth(c); h2 = auth(c)
    chg = lambda cur, new, h=h1: c.post("/api/v1/auth/change-password", headers=h, json={"current_password": cur, "new_password": new})
    assert chg("faux", "N3w-passw0rd!").status_code == 400
    assert chg(PW, "court1").status_code == 422
    assert chg(PW, "uniquementdeslettres").status_code == 422
    assert chg(PW, "N3w-passw0rd!").status_code == 204
    assert c.get("/api/v1/auth/me", headers=h1).status_code == 200  # session courante conservée
    assert c.get("/api/v1/auth/me", headers=h2).status_code == 401  # autres appareils déconnectés
    assert login(c, pw=PW).status_code == 401 and login(c, pw="N3w-passw0rd!").status_code == 200
    assert {"password.change", "password.change_fail"} <= set(actions(db))


def test_password_policy_cli(db):
    with pytest.raises(ValueError):
        create_tenant(db, "X", "x@x.fr", "short1")


# ---------- verrouillage & limitation ----------
def test_lockout_after_failures_then_unlock(sec, db):
    c = sec()
    for _ in range(5):
        assert login(c, pw="mauvais!pass1").status_code == 401
    r = login(c)  # le bon mot de passe est refusé : compte verrouillé, même message
    assert r.status_code == 401 and r.json()["detail"] == "Identifiants invalides"
    assert {"login.locked", "login.blocked"} <= set(actions(db))
    u = db.query(User).one(); u.locked_until = now() - timedelta(seconds=1); db.commit()
    assert login(c).status_code == 200 and db.query(User).one().failed_logins == 0


def test_uniform_error_for_unknown(sec):
    c = sec()
    bodies = {login(c, "nobody@acme.fr", "x" * 12).text, login(c, "a@acme.fr", "x" * 12).text,
              login(c, "a@acme.fr", PW, "Inconnu").text}
    assert len(bodies) == 1


def test_login_rate_limit_per_ip(sec):
    c = sec(login_rate_per_min=3)
    codes = [login(c, "nobody@acme.fr", "x" * 12).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    assert login(c, "nobody@acme.fr", "x" * 12).headers["retry-after"].isdigit()


def test_chat_rate_limit_per_user(sec, db):
    c = sec(chat_rate_per_min=2); h = auth(c)
    cid = c.post("/api/v1/conversations", headers=h).json()["id"]
    codes = [c.post(f"/api/v1/conversations/{cid}/messages", headers=h, json={"content": "x", "use_documents": False}).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429]


# ---------- RBAC ----------
def test_rbac_per_route_and_denial_audit(sec, db):
    c = sec(); auth(c)
    add_user(db, "d@acme.fr", "lecteur", ["docs:read"]); h = auth(c, "d@acme.fr")
    assert c.get("/api/v1/conversations", headers=h).status_code == 403
    assert c.get("/api/v1/search", headers=h, params={"q": "contrat"}).status_code == 200
    assert c.get("/api/v1/documents", headers=h).status_code == 200
    assert c.get("/api/v1/admin/users", headers=h).status_code == 403
    assert c.get("/api/v1/admin/audit", headers=h).status_code == 403
    assert c.get("/api/v1/data-sources", headers=h).status_code == 403
    assert "access.denied" in actions(db)
    add_user(db, "m@acme.fr", "gestion", ["admin:users"]); hm = auth(c, "m@acme.fr")
    assert c.get("/api/v1/admin/users", headers=hm).status_code == 200
    assert c.get("/api/v1/data-sources", headers=hm).status_code == 403  # admin:users ≠ admin:*


# ---------- gestion des utilisateurs et rôles ----------
def test_users_crud_and_validation(sec, db):
    c = sec(); h = auth(c)
    c.post("/api/v1/admin/roles", headers=h, json={"name": "employe", "permissions": ["chat:use", "docs:read"]})
    mk = lambda **kw: c.post("/api/v1/admin/users", headers=h, json={"email": "Eva@Acme.fr", "password": "Str0ng-passw0rd", **kw})
    r = mk(roles=["employe"]); assert r.status_code == 201 and r.json()["email"] == "eva@acme.fr" and r.json()["roles"] == ["employe"]
    assert mk().status_code == 409
    assert c.post("/api/v1/admin/users", headers=h, json={"email": "b@acme.fr", "password": "faible"}).status_code == 422
    assert c.post("/api/v1/admin/users", headers=h, json={"email": "b@acme.fr", "password": "Str0ng-passw0rd", "roles": ["nope"]}).status_code == 400
    assert c.post("/api/v1/admin/users", headers=h, json={"email": "pasunemail", "password": "Str0ng-passw0rd"}).status_code == 422
    he = auth(c, "eva@acme.fr", "Str0ng-passw0rd")
    assert c.get("/api/v1/conversations", headers=he).status_code == 200
    uid = r.json()["id"]
    assert c.patch(f"/api/v1/admin/users/{uid}", headers=h, json={"is_active": False}).json()["is_active"] is False
    assert c.get("/api/v1/auth/me", headers=he).status_code == 401  # sessions révoquées à la désactivation
    assert login(c, "eva@acme.fr", "Str0ng-passw0rd").status_code == 401
    assert len(c.get("/api/v1/admin/users", headers=h).json()) == 2
    assert {"user.create", "user.update"} <= set(actions(db))


def test_last_admin_protection(sec, db):
    c = sec(); h = auth(c)
    me = c.get("/api/v1/auth/me", headers=h).json()["id"]
    assert c.patch(f"/api/v1/admin/users/{me}", headers=h, json={"is_active": False}).status_code == 409
    assert c.patch(f"/api/v1/admin/users/{me}", headers=h, json={"roles": []}).status_code == 409
    c.post("/api/v1/admin/users", headers=h, json={"email": "b@acme.fr", "password": "Str0ng-passw0rd", "roles": ["admin"]})
    assert c.patch(f"/api/v1/admin/users/{me}", headers=h, json={"roles": []}).status_code == 200  # un autre admin existe
    assert c.get("/api/v1/admin/users", headers=h).status_code == 403  # et l'effet est immédiat


def test_role_crud_and_immediate_effect(sec, db):
    c = sec(); h = auth(c)
    assert c.post("/api/v1/admin/roles", headers=h, json={"name": "x", "permissions": ["admin:*"]}).status_code in (400, 422)
    assert c.post("/api/v1/admin/roles", headers=h, json={"name": "compta", "permissions": ["inconnue"]}).status_code == 400
    rid = c.post("/api/v1/admin/roles", headers=h, json={"name": "compta", "permissions": ["chat:use"]}).json()["id"]
    assert c.post("/api/v1/admin/roles", headers=h, json={"name": "compta"}).status_code == 409
    uid = c.post("/api/v1/admin/users", headers=h, json={"email": "c@acme.fr", "password": "Str0ng-passw0rd", "roles": ["compta"]}).json()["id"]
    hc = auth(c, "c@acme.fr", "Str0ng-passw0rd")
    assert c.get("/api/v1/documents", headers=hc).status_code == 403
    assert c.put(f"/api/v1/admin/roles/{rid}", headers=h, json={"permissions": ["chat:use", "docs:read"]}).status_code == 200
    assert c.get("/api/v1/documents", headers=hc).status_code == 200  # même jeton : droits relus à chaque requête
    assert c.delete(f"/api/v1/admin/roles/{rid}", headers=h).status_code == 409
    c.patch(f"/api/v1/admin/users/{uid}", headers=h, json={"roles": []})
    assert c.delete(f"/api/v1/admin/roles/{rid}", headers=h).status_code == 204
    admin = next(r for r in c.get("/api/v1/admin/roles", headers=h).json() if r["name"] == "admin")
    assert admin["system"] and c.delete(f"/api/v1/admin/roles/{admin['id']}", headers=h).status_code == 400
    assert c.put(f"/api/v1/admin/roles/{admin['id']}", headers=h, json={"permissions": []}).status_code == 400


def test_reset_password_unlocks_and_revokes(sec, db):
    c = sec(); h = auth(c)
    uid = c.post("/api/v1/admin/users", headers=h, json={"email": "c@acme.fr", "password": "Str0ng-passw0rd"}).json()["id"]
    for _ in range(5): login(c, "c@acme.fr", "mauvais!pass1")
    assert next(u for u in c.get("/api/v1/admin/users", headers=h).json() if u["id"] == uid)["locked"] is True
    assert c.post(f"/api/v1/admin/users/{uid}/reset-password", headers=h, json={"password": "faible"}).status_code == 422
    assert c.post(f"/api/v1/admin/users/{uid}/reset-password", headers=h, json={"password": "Autre-passw0rd!"}).status_code == 204
    assert login(c, "c@acme.fr", "Autre-passw0rd!").status_code == 200
    assert "user.reset_password" in actions(db)


def test_admin_api_is_tenant_scoped(sec, db):
    c = sec(); h = auth(c)
    create_tenant(db, "Autre", "o@o.fr", PW)
    ho = auth(c, "o@o.fr", tenant="Autre")
    other = c.get("/api/v1/admin/users", headers=ho).json()[0]["id"]
    assert c.patch(f"/api/v1/admin/users/{other}", headers=h, json={"is_active": False}).status_code == 404
    assert c.post(f"/api/v1/admin/users/{other}/reset-password", headers=h, json={"password": "Autre-passw0rd!"}).status_code == 404
    assert [u["email"] for u in c.get("/api/v1/admin/users", headers=h).json()] == ["a@acme.fr"]
    assert all(a["user_email"] != "o@o.fr" for a in c.get("/api/v1/admin/audit", headers=h).json())


def test_audit_listing_filters_and_permission(sec, db):
    c = sec(); h = auth(c)
    login(c, pw="mauvais!pass1")
    r = c.get("/api/v1/admin/audit", headers=h).json()
    assert r[0]["action"] == "login.fail" and r[0]["ip"] and any(x["user_email"] == "a@acme.fr" for x in r)
    assert {x["action"] for x in c.get("/api/v1/admin/audit", headers=h, params={"action": "login.f"}).json()} == {"login.fail"}
    assert len(c.get("/api/v1/admin/audit", headers=h, params={"limit": 1}).json()) == 1
    assert c.get("/api/v1/admin/audit", headers=h, params={"limit": 1000}).status_code == 422
    add_user(db, "e@acme.fr", "emp", ["chat:use"])
    assert c.get("/api/v1/admin/audit", headers=auth(c, "e@acme.fr")).status_code == 403


# ---------- LDAP / Active Directory ----------
SRV = Server("mock_ad_sec")
BASE = dict(ldap_url="ldaps://dc.corp.local", ldap_base_dn="dc=corp,dc=local", ldap_tenant="Acme",
            ldap_bind_template="cn={username},ou=users,dc=corp,dc=local", ldap_user_filter="(cn={username})",
            ldap_role_map={"CN=Compta,OU=Groupes,DC=corp,DC=local": "compta"})


def seed(groups=("CN=Compta,OU=Groupes,DC=corp,DC=local",)):
    c = Connection(SRV, user="cn=admin,dc=corp,dc=local", password="x", client_strategy=MOCK_SYNC)
    c.strategy.add_entry("cn=admin,dc=corp,dc=local", {"userPassword": "x", "objectClass": "person"})
    c.strategy.add_entry("cn=alice,ou=users,dc=corp,dc=local", {"userPassword": "Ldap-pass-1", "objectClass": "person",
                         "mail": "alice@corp.local", "displayName": "Alice Martin", "memberOf": list(groups)})
    c.strategy.add_entry("cn=bob,ou=users,dc=corp,dc=local", {"userPassword": "Ldap-pass-2", "objectClass": "person",
                         "mail": "bob@corp.local"})


def fac(dn, pw):
    return Connection(SRV, user=dn, password=pw, client_strategy=MOCK_SYNC)


def test_ldap_authenticate_logic():
    seed(); s = Settings(secret_key=KEY, **BASE)
    r = ldap_authenticate(s, "alice", "Ldap-pass-1", fac)
    assert r.email == "alice@corp.local" and r.name == "Alice Martin" and r.groups == ["CN=Compta,OU=Groupes,DC=corp,DC=local"]
    assert ldap_authenticate(s, "bob", "Ldap-pass-2", fac).groups == []
    assert ldap_authenticate(s, "alice", "mauvais", fac) is None
    assert ldap_authenticate(s, "alice", "", fac) is None  # bind anonyme refusé
    assert ldap_authenticate(s, "*)(cn=*", "x", fac) is None  # injection neutralisée
    assert ldap_authenticate(s, "inconnu", "x", fac) is None
    with pytest.raises(LdapError):  # LDAP en clair refusé sans dérogation explicite
        ldap_authenticate(Settings(secret_key=KEY, **{**BASE, "ldap_url": "ldap://dc.corp.local"}), "alice", "Ldap-pass-1")


def test_ldap_unreachable_is_ldap_error():
    s = Settings(secret_key=KEY, **{**BASE, "ldap_url": "ldaps://127.0.0.1:9"})
    with pytest.raises(LdapError):
        ldap_authenticate(s, "alice", "Ldap-pass-1")


def test_ldap_provisioning_and_role_sync(sec, db):
    c = sec(); t = db.query(Tenant).one()
    db.add(Role(tenant_id=t.id, name="compta")); db.commit()
    s = Settings(secret_key=KEY, **BASE)
    u = sync_user(db, t, LdapResult("cn=alice", "alice@corp.local", "Alice", ["cn=compta,ou=groupes,dc=corp,dc=local"]), s)
    assert [r.name for r in u.roles] == ["compta"] and u.password_hash is None and u.external_id == "cn=alice"
    u = sync_user(db, t, LdapResult("cn=alice", "alice@corp.local", "Alice", []), s)  # retiré du groupe → perd le rôle
    assert u.roles == [] and db.query(User).filter_by(email="alice@corp.local").count() == 1


def test_ldap_login_flow(sec, db, monkeypatch):
    c = sec(**BASE)
    t = db.query(Tenant).one()
    r = Role(tenant_id=t.id, name="compta"); db.add(r); db.flush(); db.add(Permission(role_id=r.id, code="docs:read")); db.commit()
    seed()
    import app.api.v1.auth as authmod
    monkeypatch.setattr(authmod, "ldap_authenticate", lambda s, u, p: ldap_authenticate(s, u.split("@")[0], p, fac))
    h = auth(c, "alice@corp.local", "Ldap-pass-1")
    me = c.get("/api/v1/auth/me", headers=h).json()
    assert me["roles"] == ["compta"] and "docs:read" in me["permissions"]
    assert login(c, "alice@corp.local", "mauvais").status_code == 401
    # compte d'annuaire : pas de changement de mot de passe local, rôles non éditables à la main
    assert c.post("/api/v1/auth/change-password", headers=h, json={"current_password": "x", "new_password": "N3w-passw0rd!"}).status_code == 400
    ha = auth(c, "a@acme.fr")
    uid = next(u["id"] for u in c.get("/api/v1/admin/users", headers=ha).json() if u["email"] == "alice@corp.local")
    assert c.patch(f"/api/v1/admin/users/{uid}", headers=ha, json={"roles": []}).status_code == 409
    assert c.get("/api/v1/admin/users", headers=ha).json()[1]["auth"] == "ldap"
    # le compte local « a@acme.fr » reste local : un échec LDAP ne le contourne pas
    assert login(c, "a@acme.fr", "mauvais!pass1").status_code == 401


def test_ldap_down_is_401_and_audited(sec, db, monkeypatch):
    c = sec(**BASE)
    import app.api.v1.auth as authmod
    def boom(*a): raise LdapError("annuaire indisponible")
    monkeypatch.setattr(authmod, "ldap_authenticate", boom)
    assert login(c, "alice@corp.local", "Ldap-pass-1").status_code == 401
    assert "login.ldap_error" in actions(db)
    assert login(c).status_code == 200  # les comptes locaux continuent de fonctionner


# ---------- migration ----------
def test_migration_0002_upgrades_old_schema(tmp_path, monkeypatch):
    import sqlite3
    from alembic import command
    from alembic.config import Config
    from app.core import config
    db = tmp_path / "m.db"
    monkeypatch.setenv("ELYSION_DATABASE_URL", f"sqlite:///{db}"); monkeypatch.setenv("ELYSION_SECRET_KEY", KEY)
    config.get_settings.cache_clear()
    cfg = Config("alembic.ini"); cfg.set_main_option("script_location", "alembic")
    command.upgrade(cfg, "0001")
    cx = sqlite3.connect(db)  # on revient au schéma d'avant le Sprint 6
    cx.execute("ALTER TABLE users DROP COLUMN failed_logins"); cx.execute("ALTER TABLE users DROP COLUMN locked_until")
    cx.execute("DROP TABLE sessions"); cx.commit(); cx.close()
    command.upgrade(cfg, "head")
    cx = sqlite3.connect(db)
    cols = {r[1] for r in cx.execute("PRAGMA table_info(users)")}
    assert {"failed_logins", "locked_until"} <= cols
    assert cx.execute("SELECT name FROM sqlite_master WHERE name='sessions'").fetchone()
    cx.close(); config.get_settings.cache_clear()
