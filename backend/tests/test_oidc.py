import base64
import hashlib
import time
from urllib.parse import parse_qs, urlparse
import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from app.core.config import Settings, get_settings
from app.models import AuditLog, Role, Tenant, User
from app.security import oidc
from app.security.auth import hash_password

ISS = "https://login.microsoftonline.com/11111111-2222-3333-4444-555555555555/v2.0"
CID = "client-elysion"


class FakeIdP:
    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid, self.claims, self.token_calls, self.fail_token, self.meta_issuer = "k1", {}, [], False, ISS
        self.challenge = None

    def jwks(self):
        j = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {"keys": [{**j, "kid": self.kid, "use": "sig"}]}

    def id_token(self, nonce, **over):
        now = int(time.time())
        c = {"iss": ISS, "aud": CID, "sub": "pairwise-sub", "oid": "oid-123", "iat": now, "exp": now + 600, "nonce": nonce,
             "preferred_username": "Lea.Martin@Lumen.fr", "name": "Léa Martin", **self.claims, **over}
        c = {k: v for k, v in c.items() if v is not None}
        return jwt.encode(c, self.key, "RS256", headers={"kid": self.kid})

    def handler(self, req: httpx.Request):
        u = str(req.url)
        if u.endswith("/.well-known/openid-configuration"):
            base = "https://login.microsoftonline.com/x/oauth2/v2.0"
            return httpx.Response(200, json={"issuer": self.meta_issuer, "authorization_endpoint": base + "/authorize",
                                             "token_endpoint": base + "/token", "jwks_uri": "https://login.microsoftonline.com/x/keys"})
        if u.endswith("/keys"):
            return httpx.Response(200, json=self.jwks())
        if u.endswith("/token"):
            f = parse_qs(req.content.decode())
            self.token_calls.append(f)
            v = f["code_verifier"][0]
            ok = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode() == self.challenge
            if self.fail_token or not ok or f["client_secret"] != ["s3cret"] or f["code"] != ["good-code"]:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "secret détail"})
            return httpx.Response(200, json={"id_token": self.id_token(self.nonce), "access_token": "ignored"})
        return httpx.Response(404)


def settings(**kw):
    base = dict(secret_key="k" * 40, deployment_mode="hybrid", oidc_issuer=ISS, oidc_client_id=CID, oidc_client_secret="s3cret",
                oidc_tenant="Lumen", oidc_redirect_uri="https://elysion.lumen.fr/api/v1/auth/oidc/callback")
    return Settings(**{**base, **kw})


@pytest.fixture
def sso(client, db):
    oidc._cache.clear()
    idp = FakeIdP()
    t = Tenant(name="Lumen"); db.add(t); db.flush()
    r = Role(tenant_id=t.id, name="employe"); db.add(r)
    db.add(User(tenant_id=t.id, email="lea.martin@lumen.fr", full_name="Léa", password_hash=hash_password("Motdepasse-2026")))
    db.commit()
    box = {"s": settings()}
    ov = client.app.dependency_overrides
    ov[get_settings] = lambda: box["s"]
    ov[oidc.http_client] = lambda: httpx.Client(transport=httpx.MockTransport(idp.handler))
    return client, idp, box, t


def login(c, idp, code="good-code", tamper_state=False):
    r = c.get("/api/v1/auth/oidc/start", follow_redirects=False)
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    idp.challenge, idp.nonce = q["code_challenge"][0], q["nonce"][0]
    state = "forged" if tamper_state else q["state"][0]
    return c.get("/api/v1/auth/oidc/callback", params={"code": code, "state": state}, follow_redirects=False), q, r


def err(r):
    assert r.status_code == 303
    loc = r.headers["location"]
    return parse_qs(urlparse(loc).query).get("sso_error", [None])[0]


def test_config_endpoint(sso):
    c, _, box, _ = sso
    assert c.get("/api/v1/auth/oidc/config").json() == {"enabled": True, "label": "Microsoft", "tenant": "Lumen"}
    box["s"] = Settings(secret_key="k" * 40)
    assert c.get("/api/v1/auth/oidc/config").json()["enabled"] is False
    assert c.get("/api/v1/auth/oidc/start", follow_redirects=False).status_code == 404


def test_full_flow_links_existing_account(sso, db):
    c, idp, _, t = sso
    r, q, start = login(c, idp)
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == [CID] and q["response_type"] == ["code"]
    sc = start.headers["set-cookie"]
    assert "elysion_oidc=" in sc and "HttpOnly" in sc and "samesite=lax" in sc.lower() and "Path=/api/v1/auth/oidc" in sc
    assert err(r) is None and r.headers["location"] == "/"
    cookies = r.headers.get_list("set-cookie")
    assert any(x.startswith("elysion_refresh=") and "samesite=strict" in x.lower() for x in cookies)
    assert any(x.startswith("elysion_oidc=") and ("Max-Age=0" in x or "expires" in x.lower()) for x in cookies)  # état consommé
    u = db.query(User).filter_by(email="lea.martin@lumen.fr").one()
    assert u.sso_subject == f"oidc:{ISS}|oid-123" and u.password_hash  # mot de passe conservé
    # la session SSO fonctionne comme une session classique
    tok = c.post("/api/v1/auth/refresh", headers={"X-Requested-With": "elysion"}).json()["access_token"]
    assert c.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + tok}).json()["email"] == "lea.martin@lumen.fr"
    assert db.query(AuditLog).filter_by(action="login.ok").one().detail == {"sso": True}
    # 2e connexion : retrouvé par l'identifiant immuable même si l'e-mail change
    idp.claims = {"preferred_username": "lea.m@lumen.fr"}
    assert err(login(c, idp)[0]) is None
    assert idp.token_calls[0]["redirect_uri"] == ["https://elysion.lumen.fr/api/v1/auth/oidc/callback"]


@pytest.mark.parametrize("claims,code", [
    ({"aud": "autre-appli"}, "token"), ({"iss": "https://login.microsoftonline.com/autre/v2.0"}, "token"),
    ({"exp": int(time.time()) - 3600}, "token"), ({"nonce": "rejoue"}, "token"),
    ({"preferred_username": None}, "no_email"), ({"preferred_username": "x@pirate.com"}, "unknown_user"),
])
def test_token_checks(sso, db, claims, code):
    c, idp, _, _ = sso
    idp.claims = claims
    assert err(login(c, idp)[0]) == code
    assert db.query(User).filter(User.sso_subject.is_not(None)).count() == 0
    assert db.query(AuditLog).filter_by(action="login.sso_fail").one().detail["reason"] == code
    assert not c.cookies.get("elysion_refresh")


def test_bad_signature_and_algorithm(sso):
    c, idp, _, _ = sso
    real = idp.key
    idp.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)  # signe avec une autre clé que celle publiée
    idp.jwks = lambda: {"keys": [{**jwt.algorithms.RSAAlgorithm.to_jwk(real.public_key(), as_dict=True), "kid": "k1"}]}
    assert err(login(c, idp)[0]) == "token"
    idp.id_token = lambda nonce, **o: jwt.encode({"iss": ISS, "aud": CID, "sub": "s", "nonce": nonce, "exp": 9999999999, "iat": 1,
                                                  "email": "lea.martin@lumen.fr"}, "k" * 40, "HS256")
    assert err(login(c, idp)[0]) == "token"  # « alg » imposé : pas de HS256 avec une clé publique


def test_state_csrf_and_code_errors(sso):
    c, idp, _, _ = sso
    assert err(login(c, idp, tamper_state=True)[0]) == "state"
    assert err(c.get("/api/v1/auth/oidc/callback", params={"code": "good-code", "state": "x"}, follow_redirects=False)) == "state"
    assert err(login(c, idp, code="mauvais")[0]) == "token"
    r = c.get("/api/v1/auth/oidc/start", follow_redirects=False)
    st = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    assert err(c.get("/api/v1/auth/oidc/callback", params={"error": "access_denied", "state": st}, follow_redirects=False)) == "denied"


def test_conflict_disabled_domain_autocreate(sso, db):
    c, idp, box, t = sso
    u = db.query(User).filter_by(email="lea.martin@lumen.fr").one()
    u.sso_subject = "oidc:autre|x"; db.commit()
    assert err(login(c, idp)[0]) == "conflict"  # jamais de prise de contrôle d'un compte lié à une autre identité
    u.sso_subject, u.is_active = None, False; db.commit()
    assert err(login(c, idp)[0]) == "disabled"
    u.is_active = True; db.commit()
    box["s"] = settings(oidc_allowed_domains=["autre.fr"])
    assert err(login(c, idp)[0]) == "domain"
    box["s"] = settings(oidc_auto_create=True)
    idp.claims = {"preferred_username": "nouveau@lumen.fr", "oid": "oid-new", "name": "Nouveau Salarié"}
    assert err(login(c, idp)[0]) is None
    n = db.query(User).filter_by(email="nouveau@lumen.fr").one()
    assert n.password_hash is None and [r.name for r in n.roles] == ["employe"] and n.full_name == "Nouveau Salarié"
    assert c.post("/api/v1/auth/login", json={"tenant": "Lumen", "email": "nouveau@lumen.fr", "password": "x" * 12}).status_code == 401


def test_provider_unavailable_and_multitenant_issuer(sso):
    c, idp, _, _ = sso
    idp.meta_issuer = "https://login.microsoftonline.com/{tenantid}/v2.0"  # émetteur « common » : refusé
    r = c.get("/api/v1/auth/oidc/start", follow_redirects=False)
    assert err(r) == "config"
    oidc._cache.clear()
    c.app.dependency_overrides[oidc.http_client] = lambda: httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(500)))
    assert err(c.get("/api/v1/auth/oidc/start", follow_redirects=False)) == "unavailable"


def test_deployment_rules():
    settings().validate_deployment()
    with pytest.raises(RuntimeError, match="on-premise"):
        settings(deployment_mode="onprem").validate_deployment()
    settings(deployment_mode="onprem", oidc_issuer="https://adfs.lumen.local/adfs").validate_deployment()  # fournisseur sur site
    with pytest.raises(RuntimeError, match="requis"):
        settings(oidc_client_id="").validate_deployment()
    with pytest.raises(RuntimeError, match="HTTPS"):
        settings(env="prod", cookie_secure=True, database_url="postgresql+psycopg://x/y", oidc_redirect_uri="http://x/cb").validate_deployment()
